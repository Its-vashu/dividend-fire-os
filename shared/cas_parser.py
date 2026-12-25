"""
CAS PARSER — read an Indian Consolidated Account Statement (CAS) PDF **entirely on this
machine**. No upload, no API, no third party, no network call of any kind (Rule #10).

WHY
---
Two apps can disagree on invested capital, or one can miss a folio entirely. Neither app is
the authority. The CAS is:
it is issued by the registrars (CAMS / KFintech) against the PAN, covers every folio at
every AMC, and is the document both apps are ultimately derived from — Rule #66's
"the RTA/broker is the authority", in its strongest available form.

WHAT THIS MODULE IS
-------------------
A pure, offline reader: bytes -> text -> a typed statement dict. It knows nothing about
this repo's stores; the reconciliation against assets.json / holdings.json lives in
engines/data/cas_import.py. That split keeps the format logic unit-testable against a
SYNTHETIC fixture with no real statement present.

HONESTY RULES BAKED IN (Rule #1 / Rule #30)
-------------------------------------------
  * A value that is not printed in the statement comes back as None. Never inferred,
    never interpolated, never carried over from a neighbouring row.
  * A scheme name that does not literally say "Direct" or "Regular" is plan="Unknown".
    Guessing "Direct" would silently erase a real expense leak.
  * Rows that carry an amount but NO units (stamp duty, STT, TDS, dividend payout) are
    marked changes_units=False so they can never corrupt a unit balance or a cost basis.
  * Parsing failures raise CasParseError with a diagnosable message. They never degrade
    into a half-parsed statement, because a half-parsed statement reconciled against real
    holdings would produce confident nonsense.

DEPENDENCIES: pypdf (BSD-3, already vendored in this environment) for text extraction and
for opening password-protected files. Deliberately NOT PyMuPDF/fitz — that is AGPL.
"""
from __future__ import annotations

import os
import re
from datetime import datetime

# --------------------------------------------------------------------------- errors
class CasParseError(Exception):
    """Raised when a CAS cannot be read or does not look like a CAS at all."""


class CasPasswordError(CasParseError):
    """The file is encrypted and the supplied password did not open it."""


# --------------------------------------------------------------------------- scalars
# A leading dot is legitimate: CAS/CDSL drop the leading zero on fractional units
# ('.196', '-.5'), and reading those as None would silently zero out a holding.
_NUM_RE = re.compile(r"^(?:\d+(?:\.\d+)?|\.\d+)$")
_BLANKS = {"", "-", "--", "n.a.", "na", "n/a", "nil", "none"}


def parse_amount(raw):
    """A CAS money/unit cell -> float, or None when the cell is genuinely empty.

    Handles Indian grouping ("1,23,456.78"), parenthesised negatives ("(2,000.00)") — CAS
    prints outflows that way — and leading signs. Anything that is not a clean number
    returns None rather than raising, so one odd cell cannot abort a whole statement.
    """
    if raw is None:
        return None
    s = str(raw).strip()
    if s.lower() in _BLANKS:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1].strip()
    if s.startswith("-"):
        neg, s = True, s[1:].strip()
    elif s.startswith("+"):
        s = s[1:].strip()
    s = s.replace(",", "").replace(" ", "").strip()
    if not _NUM_RE.match(s):
        return None
    val = float(s)
    return -val if neg else val


_DATE_FORMATS = ("%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%B-%Y", "%d %b %Y")


def parse_cas_date(raw):
    """A CAS date cell -> datetime.date, or None. CAMS prints DD-MMM-YYYY; the numeric
    variants are accepted defensively. An impossible date (31-Feb) returns None — it is
    never rounded into a real one."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or s.lower() in _BLANKS:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


# --------------------------------------------------------------------------- plan
_DIRECT_RE = re.compile(r"\bdirect\b", re.I)
_REGULAR_RE = re.compile(r"\bregular\b", re.I)


def detect_plan(scheme_name) -> str:
    """'Direct' | 'Regular' | 'Unknown' from the scheme name.

    Word-boundary matched on purpose: "Irregularity" must not read as Regular. And a name
    that states neither stays Unknown — defaulting to Direct would hide an expense leak,
    which is exactly the fact this whole exercise exists to pin down.
    """
    if not scheme_name:
        return "Unknown"
    s = str(scheme_name)
    direct, regular = bool(_DIRECT_RE.search(s)), bool(_REGULAR_RE.search(s))
    if direct and not regular:
        return "Direct"
    if regular and not direct:
        return "Regular"
    return "Unknown"


# --------------------------------------------------------------------------- txn kinds
# kind -> (direction, changes_units). direction: +1 adds units, -1 removes, 0 neither.
_TXN_RULES = (
    # Non-unit rows FIRST: they carry an amount and would otherwise look like purchases.
    (re.compile(r"stamp\s*duty", re.I),                      "STAMP_DUTY",       0, False),
    (re.compile(r"\bstt\b", re.I),                           "STT",              0, False),
    (re.compile(r"\btds\b|tax\s+deducted|\btax\b", re.I),    "TAX",              0, False),
    # Dividend / IDCW: reinvestment creates units, payout does not.
    (re.compile(r"(dividend|idcw).*(reinvest)", re.I),       "DIVIDEND_REINVEST", 1, True),
    (re.compile(r"(reinvest).*(dividend|idcw)", re.I),       "DIVIDEND_REINVEST", 1, True),
    (re.compile(r"dividend|idcw", re.I),                     "DIVIDEND_PAYOUT",  0, False),
    # Switches.
    (re.compile(r"switch.*\bout\b", re.I),                   "SWITCH_OUT",      -1, True),
    (re.compile(r"switch.*\bin\b", re.I),                    "SWITCH_IN",        1, True),
    # Purchases: SIP before plain, since "Purchase - SIP" matches both.
    (re.compile(r"\bsip\b|systematic\s+invest", re.I),       "SIP_PURCHASE",     1, True),
    (re.compile(r"purchase|subscription|investment", re.I),  "PURCHASE",         1, True),
    # Exits.
    (re.compile(r"redemption|redeem|repurchase", re.I),      "REDEMPTION",      -1, True),
)


def classify_txn(description) -> dict:
    """A CAS transaction description -> {kind, direction, changes_units}.

    Unrecognised rows become OTHER with direction 0 — an unknown corporate action must not
    be guessed into a purchase. Ordering matters and is asserted by the tests.
    """
    desc = "" if description is None else str(description)
    for rx, kind, direction, changes in _TXN_RULES:
        if rx.search(desc):
            return {"kind": kind, "direction": direction, "changes_units": changes,
                    "description": desc.strip()}
    return {"kind": "OTHER", "direction": 0, "changes_units": False,
            "description": desc.strip()}


# --------------------------------------------------------------------------- matching
# Words that describe the PLAN/OPTION rather than the fund itself. Stripped so that the
# same fund written two ways by two systems still matches.
_NOISE_WORDS = {
    "direct", "regular", "plan", "growth", "option", "idcw", "dividend", "payout",
    "reinvestment", "reinvest", "fund", "scheme", "the",
}
_PUNCT_RE = re.compile(r"[^a-z0-9]+")


def normalise_scheme_name(name) -> str:
    """A comparison key for a scheme name: lowercased, de-punctuated, plan/option words
    dropped. Used only for FALLBACK matching — ISIN and scheme code are preferred, because
    two different funds can normalise close to each other."""
    if not name:
        return ""
    tokens = [t for t in _PUNCT_RE.sub(" ", str(name).lower()).split() if t]
    return " ".join(t for t in tokens if t not in _NOISE_WORDS)


# --------------------------------------------------------------------------- PDF I/O
def extract_text(path: str, password: str = None) -> str:
    """The text layer of a CAS PDF — read locally, never uploaded (Rule #10).

    A `.txt` path is passed straight through, which lets the owner feed a pre-extracted
    export (and lets the tests exercise the parser without a PDF).

    Every failure is LOUD. In particular an image-only PDF — what a "Print to PDF" or
    scanned copy produces — raises rather than returning "", because an empty string would
    parse into an empty portfolio and reconcile as "you own nothing", which is the worst
    possible silent failure here.
    """
    if not path or not os.path.exists(path):
        raise CasParseError(f"no such file: {path}")

    if str(path).lower().endswith(".txt"):
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if not text.strip():
            raise CasParseError(f"{os.path.basename(path)} is empty")
        return text

    try:
        from pypdf import PdfReader
    except ImportError as e:                                    # pragma: no cover
        raise CasParseError("pypdf is required to read a CAS PDF") from e

    try:
        reader = PdfReader(path)
    except Exception as e:
        raise CasParseError(f"could not open {os.path.basename(path)}: {e}") from e

    if reader.is_encrypted:
        if not password:
            raise CasPasswordError(
                f"{os.path.basename(path)} is password protected - supply the password "
                "(the CAS password is set when the statement is requested)")
        try:
            ok = reader.decrypt(password)
        except Exception as e:
            raise CasPasswordError(f"could not decrypt {os.path.basename(path)}: {e}") from e
        if not ok:
            raise CasPasswordError(
                f"wrong password for {os.path.basename(path)} - nothing was read")

    try:
        pages = [(p.extract_text() or "") for p in reader.pages]
    except Exception as e:
        raise CasParseError(f"text extraction failed on {os.path.basename(path)}: {e}") from e

    text = "\n".join(pages)
    if not text.strip():
        raise CasParseError(
            f"{os.path.basename(path)} has no text layer - it is probably a scan or a "
            "'Print to PDF' re-print. Keep the ORIGINAL attachment from the registrar.")
    return text


# ========================================================================== statement
# LAYOUT (verified 28-Aug-2026 against the CAMS/KFintech parsers in codereverser/casparser,
# which encode the format as executable regexes — primary evidence, one step from the
# document itself). CAMS and KFintech share ONE layout; the issuer differs only by a marker
# token in the page furniture, so this is one parser, not two:
#
#   CAMSCASWS | KFINCASWS                     <- issuer marker, first pages
#   Consolidated Account Statement            <- "...Summary" = balances only, refused
#   01-Jan-2021 To 27-Aug-2026                <- statement period
#   <AMC> Mutual Fund                         <- own line, scopes everything below it
#   Folio No: 12345678 / 90  PAN: ...  KYC: OK
#   123456-<Scheme> - <Plan> (Advisor: X) Registrar : CAMS
#   ISIN: INF...
#   Opening Unit Balance: 0.000               <- end of the scheme header region
#   12-Apr-2021  Purchase - SIP   500.00  6.250  80.000  6.250    <- 6 columns
#   Closing Unit Balance: 9.000
#   NAV on 27-Aug-2026: INR 184.2051
#   Total Cost Value: 1,000.00
#   Valuation on 27-Aug-2026: INR 1,657.85
#
# Dates are DD-MMM-YYYY, numbers use Indian grouping, and OUTFLOWS ARE PARENTHESISED rather
# than signed. KFintech additionally prints some reversal rows with a cosmetic parenthesis
# whose semantic sign is the opposite — which is why the running-balance check below is
# mandatory rather than a nicety.
#
# KNOWN LIMIT: an MF Central-generated statement is a DIFFERENT document and is NOT
# supported here (casparser excludes it too). Request from CAMS or KFintech directly.

_MARKERS = (("CAMSCASWS", "CAMS"), ("KFINCASWS", "KFINTECH"),
            ("KFINTECH", "KFINTECH"), ("CAMS", "CAMS"))
_CAS_TYPE_RE = re.compile(r"consolidated\s+account\s+(statement|summary)", re.I)
_PERIOD_RE = re.compile(r"(\d{1,2}-[A-Za-z]{3}-\d{4})\s+To\s+(\d{1,2}-[A-Za-z]{3}-\d{4})", re.I)
_AMC_RE = re.compile(r"^(.+?\s+(?:MF|Mutual\s*Fund|Fund\s*House))\s*$", re.I)
_FOLIO_RE = re.compile(r"Folio\s+No\s*:\s*(\d+(?:\s*/\s*\d+)?)", re.I)
_SCHEME_RE = re.compile(r"^([A-Z0-9]{3,})\s*-\s*(.+?)\s*$", re.I)
_ISIN_RE = re.compile(r"ISIN\s*:\s*([A-Z]{2}[A-Z0-9]{9}\d)", re.I)
_REGISTRAR_RE = re.compile(r"Registrar\s*:\s*(CAMS|KFINTECH|KFIN|KARVY)\b", re.I)
_ADVISOR_RE = re.compile(r"\(\s*Advisor\s*:\s*.*?\)", re.I)
_OPENING_RE = re.compile(r"Opening\s+Unit\s+Balance", re.I)
_CLOSING_RE = re.compile(r"Closing\s+Unit\s+Balance\s*:?\s*([\d,\.\(\)\-]+)", re.I)
_NAV_RE = re.compile(r"NAV\s+on\s+(\d{1,2}-[A-Za-z]{3}-\d{4})\s*:?\s*(?:INR)?\s*([\d,\.]+)", re.I)
_COST_RE = re.compile(r"Total\s+Cost\s+Value\s*:?\s*([\d,\.\(\)\-]+)", re.I)
_VALUE_RE = re.compile(r"(?:Valuation|Market\s+Value)\s+on\s+(\d{1,2}-[A-Za-z]{3}-\d{4})"
                       r"\s*:?\s*(?:INR)?\s*([\d,\.]+)", re.I)
_TXN_RE = re.compile(r"^\s*(\d{1,2}-[A-Za-z]{3}-\d{4})\s+(.*)$")
_NUMTOKEN_RE = re.compile(r"^[\(\)\d,\.\-]+$")

UNIT_RECON_TOL = 0.01     # units print to 3-4 dp; this is generous enough for rounding


def _num_tail(rest: str):
    """Split a transaction row's remainder into (description, [numbers]).

    Numbers are peeled off the RIGHT, because the description is free text that can itself
    contain digits ("SIP Purchase - 12345"). Peeling from the right stops at the first
    non-numeric token, which is the end of the description.
    """
    tokens = [t for t in re.split(r"\s{2,}|\t", rest.strip()) if t.strip()]
    if len(tokens) <= 1:
        tokens = [t for t in rest.strip().split() if t]
    nums = []
    while tokens and _NUMTOKEN_RE.match(tokens[-1]) and parse_amount(tokens[-1]) is not None:
        nums.insert(0, parse_amount(tokens.pop()))
    return " ".join(tokens).strip(), nums


def _parse_txn_line(line: str):
    """One transaction row -> dict, or None if the line is not a transaction row at all.

    Column order is Date | Description | Amount | Units | NAV | Unit Balance. Fee rows
    (stamp duty, STT, TDS) carry ONLY an amount. Anything with an unexpected column count
    is returned with the fields it could prove and a `partial` flag — never with guessed
    positions, because mis-assigning NAV to units would corrupt the whole holding.

    None is reserved for "this line is not a transaction row" (no leading date, or an
    impossible date, or no description survives after stripping numbers off the tail) — never
    for "this looked like a transaction but had zero readable numbers". A date-led line with a
    real description and NO trailing numeric tokens (a genuinely malformed/truncated row — a
    real transaction always prints at least an Amount) used to return None here and vanish
    from the statement with no warning at all. Every real CAS transaction carries at least an
    amount, so a numberless one is corrupted, not absent — it must be REPORTED as partial, the
    same as a 2- or 3-number row, so _close_scheme()'s partial-row warning can surface it
    rather than the row silently disappearing from the holding.
    """
    m = _TXN_RE.match(line)
    if not m:
        return None
    d = parse_cas_date(m.group(1))
    if d is None:
        return None
    desc, nums = _num_tail(m.group(2))
    if not desc:
        return None
    kind = classify_txn(desc)
    row = {"date": d, "amount": None, "units": None, "nav": None, "balance": None,
           "partial": False, **kind}
    if len(nums) >= 4:
        row["amount"], row["units"], row["nav"], row["balance"] = nums[-4:]
    elif len(nums) == 1:
        row["amount"] = nums[0]
        row["partial"] = kind["changes_units"]      # a unit row with one number IS partial
    elif nums:
        row["amount"] = nums[0]
        row["balance"] = nums[-1]
        row["partial"] = True
    else:
        row["partial"] = True                        # date + description, but ZERO numbers —
                                                       # reported, never silently dropped
    return row


def _reconcile_units(transactions: list, closing):
    """Do the printed transactions actually add up to the printed closing balance?

    NOT optional. KFintech prints some reversal rows with a cosmetic parenthesis whose
    semantic sign is the opposite of what it looks like, so a statement can parse cleanly
    and still be wrong. When the printed running balance is available it is authoritative
    (it is the registrar's own arithmetic); otherwise the signed units are summed.
    """
    stated = parse_amount(closing) if not isinstance(closing, float) else closing
    unit_rows = [t for t in transactions if t.get("changes_units") and t.get("units") is not None]
    last_balance = next((t["balance"] for t in reversed(transactions)
                         if t.get("balance") is not None), None)
    computed = last_balance if last_balance is not None else round(
        sum(t["units"] for t in unit_rows), 6)
    if stated is None or computed is None:
        return {"ok": None, "computed": computed, "stated": stated, "delta": None}
    delta = round(computed - stated, 6)
    return {"ok": abs(delta) <= UNIT_RECON_TOL, "computed": computed,
            "stated": stated, "delta": delta}


def _blank_scheme():
    return {"scheme_name": None, "amfi_code": None, "isin": None, "plan": "Unknown",
            "registrar": None, "closing_units": None, "nav": None, "nav_date": None,
            "cost_value": None, "market_value": None, "transactions": []}


def parse_cas_text(text: str) -> dict:
    """A CAS's extracted text -> {source, cas_type, period, folios[], warnings[]}.

    Pure and offline: string in, dict out. Refuses a Summary statement (no transactions,
    therefore no purchase dates) and refuses text that is not a CAS at all, rather than
    returning an empty portfolio that would reconcile as "you own nothing".
    """
    if not text or not text.strip():
        raise CasParseError("empty statement text")

    head = "\n".join(text.splitlines()[:120])
    source = next((name for tok, name in _MARKERS if tok in head.upper()), None)

    m = _CAS_TYPE_RE.search(text)
    if not m:
        raise CasParseError(
            "this does not look like a Consolidated Account Statement (no 'Consolidated "
            "Account Statement/Summary' title found)")
    cas_type = m.group(1).upper()
    if cas_type == "SUMMARY":
        raise CasParseError(
            "this is a Consolidated Account SUMMARY - it carries balances only, with no "
            "transaction listing, so it cannot supply purchase dates or cost history. "
            "Request the statement again choosing 'Detailed (Includes transaction listing)'.")

    period = {"from": None, "to": None}
    pm = _PERIOD_RE.search(text)
    if pm:
        period = {"from": parse_cas_date(pm.group(1)), "to": parse_cas_date(pm.group(2))}

    folios, warnings = [], []
    amc = None
    folio = None
    scheme = None
    in_txns = False

    def _close_scheme():
        nonlocal scheme
        if scheme and (scheme["scheme_name"] or scheme["transactions"]):
            scheme["units_reconcile"] = _reconcile_units(scheme["transactions"],
                                                         scheme["closing_units"])
            if scheme["units_reconcile"]["ok"] is False:
                warnings.append(
                    f"units do not reconcile for {scheme['scheme_name']}: transactions imply "
                    f"{scheme['units_reconcile']['computed']} but the statement states "
                    f"{scheme['units_reconcile']['stated']}")
            if any(t.get("partial") for t in scheme["transactions"]):
                warnings.append(f"some rows in {scheme['scheme_name']} had an unexpected "
                                "column count and were kept partial")
            folio["schemes"].append(scheme)
        scheme = None

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue

        fm = _FOLIO_RE.search(line)
        if fm:
            _close_scheme()
            folio = {"folio": re.sub(r"\s*/\s*", " / ", fm.group(1).strip()),
                     "amc": amc, "schemes": []}
            folios.append(folio)
            in_txns = False
            continue

        am = _AMC_RE.match(line.strip())
        if am and not _FOLIO_RE.search(line) and "Registrar" not in line:
            _close_scheme()
            amc = am.group(1).strip()
            continue

        if folio is None:
            continue

        if _OPENING_RE.search(line):
            in_txns = True
            continue

        im = _ISIN_RE.search(line)
        if im and scheme is not None:
            scheme["isin"] = im.group(1).upper()
            continue

        cm = _CLOSING_RE.search(line)
        if cm and scheme is not None:
            scheme["closing_units"] = parse_amount(cm.group(1))
            in_txns = False
            continue
        nm = _NAV_RE.search(line)
        if nm and scheme is not None:
            scheme["nav_date"], scheme["nav"] = parse_cas_date(nm.group(1)), parse_amount(nm.group(2))
            continue
        km = _COST_RE.search(line)
        if km and scheme is not None:
            scheme["cost_value"] = parse_amount(km.group(1))
            continue
        vm = _VALUE_RE.search(line)
        if vm and scheme is not None:
            scheme["market_value"] = parse_amount(vm.group(2))
            continue

        if in_txns:
            txn = _parse_txn_line(line)
            if txn is not None and scheme is not None:
                scheme["transactions"].append(txn)
                continue

        sm = _SCHEME_RE.match(_ADVISOR_RE.sub("", _REGISTRAR_RE.sub("", line)).strip())
        if sm and not in_txns and _parse_txn_line(line) is None:
            _close_scheme()
            scheme = _blank_scheme()
            scheme["amfi_code"] = sm.group(1).strip()
            scheme["scheme_name"] = re.sub(r"\s{2,}", " ", sm.group(2)).strip()
            scheme["plan"] = detect_plan(scheme["scheme_name"])
            rm = _REGISTRAR_RE.search(line)
            if rm:
                scheme["registrar"] = rm.group(1).upper()

    _close_scheme()

    if not folios:
        raise CasParseError(
            "no folios found - the text does not look like a detailed CAS (or the PDF's "
            "text layer did not extract cleanly)")

    return {"source": source, "cas_type": cas_type, "period": period,
            "folios": folios, "warnings": warnings}


def parse_cas_file(path: str, password: str = None) -> dict:
    """Open a CAS (PDF or pre-extracted .txt) locally and parse it. No network, ever."""
    return parse_cas_text(extract_text(path, password=password))
