"""Offline tests for shared/cas_parser.py — the local CAS (Consolidated Account Statement)
reader.

NOTHING here touches a real statement. Every fixture is SYNTHETIC and built in this file
from obviously-fake identifiers (PAN ABCDE1234F, "TEST INVESTOR", folio 12345678 / 90).
No network, no real PDF, no personal data — Rule #10.
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from shared.cas_parser import (
    parse_amount, parse_cas_date, detect_plan, classify_txn, normalise_scheme_name,
    CasParseError,
)


# ----------------------------------------------------------------- numbers
def test_parse_amount_handles_indian_thousands_separators():
    assert parse_amount("1,23,456.78") == 123456.78
    assert parse_amount("1,234.567") == 1234.567
    assert parse_amount("500.00") == 500.0


def test_parse_amount_reads_parenthesised_negatives():
    # CAS prints redemptions/outflows in parentheses
    assert parse_amount("(2,000.00)") == -2000.0
    assert parse_amount("(0.001)") == -0.001


def test_parse_amount_reads_signed_negatives():
    assert parse_amount("-1,500.50") == -1500.5


def test_parse_amount_returns_none_for_blanks_and_dashes():
    for blank in ("", "   ", "-", "--", None, "N.A.", "NA"):
        assert parse_amount(blank) is None, blank


def test_parse_amount_never_raises_on_junk():
    assert parse_amount("Purchase") is None
    assert parse_amount("12.3.4") is None


# ----------------------------------------------------------------- dates
def test_parse_cas_date_reads_the_dd_mmm_yyyy_form():
    assert parse_cas_date("28-Feb-2027") == date(2027, 2, 28)
    assert parse_cas_date("01-Apr-2021") == date(2021, 4, 1)


def test_parse_cas_date_is_case_insensitive_on_the_month():
    assert parse_cas_date("28-FEB-2027") == date(2027, 2, 28)
    assert parse_cas_date("28-feb-2027") == date(2027, 2, 28)


def test_parse_cas_date_accepts_the_numeric_variants_some_issuers_use():
    assert parse_cas_date("28-02-2027") == date(2027, 2, 28)
    assert parse_cas_date("28/02/2027") == date(2027, 2, 28)
    assert parse_cas_date("2027-02-28") == date(2027, 2, 28)


def test_parse_cas_date_returns_none_rather_than_guessing():
    for junk in ("", None, "Purchase", "31-Feb-2027", "18-Xxx-2027"):
        assert parse_cas_date(junk) is None, junk


# ----------------------------------------------------------------- plan detection
def test_detect_plan_reads_direct_from_the_scheme_name():
    assert detect_plan("DSP Small Cap Fund - Direct Plan - Growth") == "Direct"
    assert detect_plan("Kotak Small Cap Fund - DIRECT - Growth") == "Direct"


def test_detect_plan_reads_regular_from_the_scheme_name():
    assert detect_plan("Invesco Liquid Fund - Regular Plan - Growth") == "Regular"


def test_detect_plan_is_unknown_when_the_name_says_neither():
    # A bare name must NOT be assumed Direct — assuming it would hide a live expense leak.
    assert detect_plan("Invesco Liquid Fund - Growth") == "Unknown"
    assert detect_plan("") == "Unknown"
    assert detect_plan(None) == "Unknown"


def test_detect_plan_does_not_false_positive_on_a_substring():
    # "Regular" must not be found inside an unrelated word
    assert detect_plan("HDFC Irregularity Fund - Growth") == "Unknown"


# ----------------------------------------------------------------- transaction kinds
def test_classify_txn_recognises_plain_purchases():
    k = classify_txn("Purchase")
    assert k["kind"] == "PURCHASE" and k["changes_units"] is True and k["direction"] == 1


def test_classify_txn_recognises_sip_purchases_in_their_many_spellings():
    for desc in ("Purchase - SIP", "SIP Purchase", "Systematic Investment",
                 "Purchase-SIP", "SIP PURCHASE - 12345"):
        k = classify_txn(desc)
        assert k["kind"] == "SIP_PURCHASE", desc
        assert k["changes_units"] is True and k["direction"] == 1


def test_classify_txn_recognises_redemptions_as_unit_reducing():
    k = classify_txn("Redemption")
    assert k["kind"] == "REDEMPTION" and k["changes_units"] is True and k["direction"] == -1


def test_classify_txn_distinguishes_switch_in_from_switch_out():
    assert classify_txn("Switch In - From DSP Liquid")["direction"] == 1
    assert classify_txn("Switch Out - To DSP Bluechip")["direction"] == -1
    assert classify_txn("Switch Over In")["kind"] == "SWITCH_IN"
    assert classify_txn("Switch Over Out")["kind"] == "SWITCH_OUT"


def test_stamp_duty_and_stt_do_not_change_units():
    # These rows carry an AMOUNT but no units. Counting them as purchases would corrupt
    # both the unit balance and the cost basis.
    for desc in ("*** Stamp Duty ***", "*** STT Paid ***", "***STAMP DUTY***"):
        k = classify_txn(desc)
        assert k["changes_units"] is False, desc
        assert k["direction"] == 0


def test_dividend_payout_does_not_change_units_but_reinvestment_does():
    assert classify_txn("Dividend Payout")["changes_units"] is False
    assert classify_txn("IDCW Payout")["changes_units"] is False
    rein = classify_txn("Dividend Reinvestment")
    assert rein["changes_units"] is True and rein["direction"] == 1
    assert classify_txn("IDCW Reinvestment")["kind"] == "DIVIDEND_REINVEST"


def test_tax_rows_do_not_change_units():
    for desc in ("*** TDS ***", "Tax Deducted at Source"):
        assert classify_txn(desc)["changes_units"] is False, desc


def test_classify_txn_falls_back_to_other_without_guessing_a_direction():
    k = classify_txn("Some Unrecognised Corporate Action")
    assert k["kind"] == "OTHER" and k["direction"] == 0 and k["changes_units"] is False


def test_classify_txn_never_raises_on_empty():
    assert classify_txn("")["kind"] == "OTHER"
    assert classify_txn(None)["kind"] == "OTHER"


# ----------------------------------------------------------------- name normalisation
def test_normalise_scheme_name_strips_plan_option_and_punctuation_for_matching():
    a = normalise_scheme_name("DSP Small Cap Fund - Direct Plan - Growth")
    b = normalise_scheme_name("DSP  SMALL CAP FUND (Direct Plan) Growth Option")
    assert a == b


def test_normalise_scheme_name_keeps_genuinely_different_funds_apart():
    assert (normalise_scheme_name("DSP Small Cap Fund - Direct - Growth")
            != normalise_scheme_name("DSP Large Cap Fund - Direct - Growth"))


def test_normalise_scheme_name_handles_none():
    assert normalise_scheme_name(None) == ""


# ----------------------------------------------------------------- error type
def test_cas_parse_error_is_an_exception():
    assert issubclass(CasParseError, Exception)


# ----------------------------------------------------------------- PDF plumbing
# A real CAS arrives as a PASSWORD-PROTECTED PDF, so the opening path is not incidental —
# it is the first thing that will fail in the owner's hands. These build genuine encrypted
# PDFs on disk (reportlab + pypdf, both offline) and open them the way the engine will.
import tempfile                                                          # noqa: E402
from shared.cas_parser import extract_text, CasPasswordError             # noqa: E402


def _make_pdf(lines, password=None, with_text=True):
    """A throwaway PDF in a temp dir. with_text=False makes an image-only page (no text
    layer) to stand in for a scanned/re-printed statement."""
    from reportlab.pdfgen import canvas
    from pypdf import PdfReader, PdfWriter
    d = tempfile.mkdtemp()
    plain = os.path.join(d, "plain.pdf")
    c = canvas.Canvas(plain)
    if with_text:
        y = 800
        for ln in lines:
            c.drawString(40, y, ln)
            y -= 14
    else:
        c.rect(100, 100, 200, 200, fill=1)      # ink, but no text objects
    c.save()
    if not password:
        return plain
    enc = os.path.join(d, "enc.pdf")
    w = PdfWriter()
    w.append(PdfReader(plain))
    w.encrypt(user_password=password, algorithm="AES-256")
    w.write(enc)
    return enc


def test_extract_text_reads_a_plain_pdf():
    p = _make_pdf(["Folio No: 12345678 / 90", "Closing Unit Balance: 150.25"])
    txt = extract_text(p)
    assert "12345678 / 90" in txt and "150.25" in txt


def test_extract_text_opens_an_encrypted_pdf_with_the_right_password():
    p = _make_pdf(["Folio No: 12345678 / 90"], password="ABCDE1234F")
    assert "12345678 / 90" in extract_text(p, password="ABCDE1234F")


def test_extract_text_refuses_an_encrypted_pdf_without_a_password():
    p = _make_pdf(["Folio No: 12345678 / 90"], password="ABCDE1234F")
    try:
        extract_text(p)
        raise AssertionError("should have raised")
    except CasPasswordError as e:
        assert "password" in str(e).lower()


def test_extract_text_refuses_a_wrong_password_rather_than_returning_junk():
    p = _make_pdf(["Folio No: 12345678 / 90"], password="ABCDE1234F")
    try:
        extract_text(p, password="WRONG9999X")
        raise AssertionError("should have raised")
    except CasPasswordError:
        pass


def test_extract_text_rejects_a_pdf_with_no_text_layer():
    # A "Print to PDF" / scanned copy has no extractable text. Silently returning "" would
    # look like an empty portfolio, so this must fail loudly.
    p = _make_pdf([], with_text=False)
    try:
        extract_text(p)
        raise AssertionError("should have raised")
    except CasParseError as e:
        assert "text" in str(e).lower()


def test_extract_text_on_a_missing_file_raises_cas_parse_error():
    try:
        extract_text(os.path.join("no", "such", "file.pdf"))
        raise AssertionError("should have raised")
    except CasParseError:
        pass


def test_extract_text_passes_through_a_plain_text_export():
    # Lets the owner (or a test) feed pre-extracted text without a PDF at all.
    d = tempfile.mkdtemp()
    p = os.path.join(d, "cas.txt")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("Folio No: 12345678 / 90\n")
    assert "12345678 / 90" in extract_text(p)


# ----------------------------------------------------------------- leading-dot decimals
# CAS/CDSL statements drop the leading zero on fractional units ('.196', '-.5'). Reading
# those as None would silently zero out a holding.
def test_parse_amount_reads_a_leading_dot_decimal():
    assert parse_amount(".196") == 0.196
    assert parse_amount("-.5") == -0.5
    assert parse_amount("(.25)") == -0.25


# ----------------------------------------------------------------- the statement parser
# A SYNTHETIC CAS built to the layout documented from the CAMS/KFintech parsers:
# AMC line -> "Folio No:" -> "<amfi>-<scheme> ... Registrar : CAMS" -> "ISIN:" ->
# "Opening Unit Balance" -> six-column transaction rows -> per-scheme closing block.
# Every identifier here is fake.
from shared.cas_parser import parse_cas_text, parse_cas_file   # noqa: E402

SYNTHETIC_CAS = """CAMSCASWS
Consolidated Account Statement
01-Jan-2021 To 27-Aug-2026

Email Id: test.investor@example.com
TEST INVESTOR
1 FAKE STREET
Mobile: +910000000000

DSP Mutual Fund
Folio No: 12345678 / 90    PAN: ABCDE1234F    KYC: OK    PAN: OK
200101-DSP Small Cap Fund - Direct Plan - Growth (Advisor: DIRECT) Registrar : CAMS
ISIN: INF000A01AA1
Opening Unit Balance: 0.000
12-Apr-2021    *** Stamp Duty ***                     0.03
12-Apr-2021    Purchase - SIP                       500.00      6.250     80.000      6.250
12-May-2021    Purchase - SIP                       500.00      6.010     83.200     12.260
20-Jun-2023    Redemption                        (1,000.00)    (3.260)   306.750      9.000
Closing Unit Balance: 9.000
NAV on 27-Aug-2026: INR 184.2051
Total Cost Value: 1,000.00
Valuation on 27-Aug-2026: INR 1,657.85

Invesco Mutual Fund
Folio No: 99887766 / 11    PAN: ABCDE1234F    KYC: OK
200105-Invesco Liquid Fund - Regular Plan - Growth (Advisor: ARN-00000) Registrar : KFINTECH
ISIN: INF000B01BB2
Opening Unit Balance: 0.000
03-Jul-2023    Purchase                          14,200.00     5.0  2840.000      5.0
Closing Unit Balance: 5.0
NAV on 27-Aug-2026: INR 2846.1175
Total Cost Value: 14,200.00
Valuation on 27-Aug-2026: INR 14,230.59
"""


def _parsed():
    return parse_cas_text(SYNTHETIC_CAS)


def test_parser_identifies_the_issuer_from_its_marker_token():
    assert _parsed()["source"] == "CAMS"


def test_parser_identifies_a_kfintech_statement_too():
    assert parse_cas_text(SYNTHETIC_CAS.replace("CAMSCASWS", "KFINCASWS"))["source"] == "KFINTECH"


def test_parser_rejects_a_summary_statement_because_it_has_no_transactions():
    # "Consolidated Account Summary" = balances only. Parsing it would yield holdings with
    # no dates and no cost history, which must be refused rather than half-used.
    summary = SYNTHETIC_CAS.replace("Consolidated Account Statement",
                                    "Consolidated Account Summary")
    try:
        parse_cas_text(summary)
        raise AssertionError("should have raised")
    except CasParseError as e:
        assert "detailed" in str(e).lower()


def test_parser_reads_the_statement_period():
    p = _parsed()["period"]
    assert p["from"] == date(2021, 1, 1) and p["to"] == date(2026, 8, 27)


def test_parser_finds_both_folios_with_their_amcs():
    folios = _parsed()["folios"]
    assert [f["folio"] for f in folios] == ["12345678 / 90", "99887766 / 11"]
    assert [f["amc"] for f in folios] == ["DSP Mutual Fund", "Invesco Mutual Fund"]


def test_parser_reads_the_scheme_header_fields():
    s = _parsed()["folios"][0]["schemes"][0]
    assert s["amfi_code"] == "200101"
    assert s["isin"] == "INF000A01AA1"
    assert s["registrar"] == "CAMS"
    assert s["plan"] == "Direct"
    assert "DSP Small Cap Fund" in s["scheme_name"]


def test_parser_reads_the_regular_plan_fund_as_regular():
    # The whole point of the exercise: this is the fund with a live expense leak.
    s = _parsed()["folios"][1]["schemes"][0]
    assert s["plan"] == "Regular" and s["registrar"] == "KFINTECH"


def test_parser_reads_the_per_scheme_closing_block():
    s = _parsed()["folios"][0]["schemes"][0]
    assert s["closing_units"] == 9.0
    assert s["nav"] == 184.2051 and s["nav_date"] == date(2026, 8, 27)
    assert s["cost_value"] == 1000.0
    assert s["market_value"] == 1657.85


def test_parser_reads_every_transaction_row():
    s = _parsed()["folios"][0]["schemes"][0]
    assert len(s["transactions"]) == 4
    assert [t["kind"] for t in s["transactions"]] == [
        "STAMP_DUTY", "SIP_PURCHASE", "SIP_PURCHASE", "REDEMPTION"]


def test_a_fee_row_has_an_amount_but_no_units():
    duty = _parsed()["folios"][0]["schemes"][0]["transactions"][0]
    assert duty["amount"] == 0.03
    assert duty["units"] is None and duty["changes_units"] is False


def test_parser_reads_a_parenthesised_redemption_as_negative_units():
    red = _parsed()["folios"][0]["schemes"][0]["transactions"][3]
    assert red["amount"] == -1000.0 and red["units"] == -3.260
    assert red["balance"] == 9.0


def test_the_running_balance_reconciles_against_the_stated_closing_units():
    # Mandatory, not optional: KFintech prints some units with a cosmetic sign. If the
    # transactions do not add up to the stated closing balance, the parse is not trusted.
    s = _parsed()["folios"][0]["schemes"][0]
    assert s["units_reconcile"]["ok"] is True
    assert abs(s["units_reconcile"]["computed"] - 9.0) < 1e-6


def test_a_statement_whose_units_do_not_add_up_is_flagged_loudly():
    broken = SYNTHETIC_CAS.replace("Closing Unit Balance: 9.000", "Closing Unit Balance: 99.000")
    s = parse_cas_text(broken)["folios"][0]["schemes"][0]
    assert s["units_reconcile"]["ok"] is False
    assert any("reconcile" in w.lower() for w in parse_cas_text(broken)["warnings"])


def test_parser_refuses_text_that_is_not_a_cas_at_all():
    try:
        parse_cas_text("Dear customer, your electricity bill is due.")
        raise AssertionError("should have raised")
    except CasParseError:
        pass


def test_parse_cas_file_works_end_to_end_on_an_encrypted_pdf():
    p = _make_pdf(SYNTHETIC_CAS.split("\n"), password="TestPass123")
    cas = parse_cas_file(p, password="TestPass123")
    assert cas["source"] == "CAMS" and len(cas["folios"]) == 2
    assert cas["folios"][1]["schemes"][0]["closing_units"] == 5.0


# ----------------------------------------------------------------------------- edge cases
# A folio number recurring under two AMCs (RTA-scoped, not globally unique —
# CHANGELOG-documented), a zero-balance folio (the "include zero-balance folios" checkbox),
# and a malformed row that must be REPORTED rather than silently dropped. Every identifier
# below is INVENTED for this test file — no real folio, PAN, scheme or amount.

# SYNTHETIC — same fake folio number "55550000 / 01" recurs under two DIFFERENT AMCs. Real
# CAS folio numbers are RTA-scoped, not globally unique (casparser's own CHANGELOG documents a
# "folio collision" bug fix for exactly this). The parser's primary key must be
# (AMC/registrar, folio, scheme) — folio alone would silently merge two unrelated funds.
DUPLICATE_FOLIO_CAS = """CAMSCASWS
Consolidated Account Statement
01-Jan-2021 To 27-Aug-2026

PPFAS Mutual Fund
Folio No: 55550000 / 01    PAN: ABCDE1234F    KYC: OK
100001-PPFAS Flexi Cap Fund - Direct Plan - Growth (Advisor: DIRECT) Registrar : CAMS
ISIN: INF999K01AA1
Opening Unit Balance: 0.000
05-Feb-2022    Purchase                          1,000.00     10.000     100.000     10.000
Closing Unit Balance: 10.000
NAV on 27-Aug-2026: INR 150.0000
Total Cost Value: 1,000.00
Valuation on 27-Aug-2026: INR 1,500.00

Mirae Asset Mutual Fund
Folio No: 55550000 / 01    PAN: ABCDE1234F    KYC: OK
200002-Mirae Asset Bluechip Fund - Direct Plan - Growth (Advisor: DIRECT) Registrar : CAMS
ISIN: INF999K01BB2
Opening Unit Balance: 0.000
10-Mar-2022    Purchase                          2,000.00     20.000     100.000     20.000
Closing Unit Balance: 20.000
NAV on 27-Aug-2026: INR 80.0000
Total Cost Value: 2,000.00
Valuation on 27-Aug-2026: INR 1,600.00
"""


def test_a_recurring_folio_number_under_two_amcs_stays_two_separate_folios():
    # Folio numbers are RTA-scoped, not globally unique. The same number under HDFC and
    # MIRAE must produce TWO entries, never be merged into one.
    cas = parse_cas_text(DUPLICATE_FOLIO_CAS)
    assert len(cas["folios"]) == 2
    assert [f["folio"] for f in cas["folios"]] == ["55550000 / 01", "55550000 / 01"]
    assert [f["amc"] for f in cas["folios"]] == ["PPFAS Mutual Fund", "Mirae Asset Mutual Fund"]
    # and each carries its OWN scheme — no cross-contamination between the two AMCs
    assert cas["folios"][0]["schemes"][0]["isin"] == "INF999K01AA1"
    assert cas["folios"][1]["schemes"][0]["isin"] == "INF999K01BB2"
    assert cas["folios"][0]["schemes"][0]["closing_units"] == 10.0
    assert cas["folios"][1]["schemes"][0]["closing_units"] == 20.0


# SYNTHETIC — a fully-exited (zero-balance) folio, the shape produced by KFintech/CAMS's
# "include zero-balance folios" checkbox: Opening and Closing Unit Balance both 0.000, and in
# this case no transaction rows survived the statement's retention window at all.
ZERO_BALANCE_CAS = """KFINCASWS
Consolidated Account Statement
01-Jan-2021 To 27-Aug-2026

Franklin Templeton Mutual Fund
Folio No: 77770000 / 02    PAN: ABCDE1234F    KYC: OK
300003-Franklin India Bluechip Fund - Regular Plan - Growth (Advisor: ARN-11111) Registrar : KFINTECH
ISIN: INF999K01CC3
Opening Unit Balance: 0.000
Closing Unit Balance: 0.000
NAV on 27-Aug-2026: INR 55.0000
Total Cost Value: 0.00
Valuation on 27-Aug-2026: INR 0.00
"""


def test_a_zero_balance_exited_folio_is_kept_not_dropped():
    # A fully-redeemed folio (zero units, zero transactions) must still appear — dropping it
    # would silently hide that the owner ever held (and exited) this fund.
    cas = parse_cas_text(ZERO_BALANCE_CAS)
    assert len(cas["folios"]) == 1
    s = cas["folios"][0]["schemes"][0]
    assert s["closing_units"] == 0.0
    assert s["transactions"] == []
    assert s["plan"] == "Regular"
    # zero transactions reconciles trivially against a zero closing balance
    assert s["units_reconcile"]["ok"] is True


# SYNTHETIC — a malformed transaction row: a real date, a real description, but the amount
# column was lost in extraction (zero trailing numeric tokens). Every genuine CAS transaction
# prints at least an Amount, so this is corruption, not a legitimately numberless row.
MALFORMED_ROW_CAS = """CAMSCASWS
Consolidated Account Statement
01-Jan-2021 To 27-Aug-2026

Motilal Oswal Mutual Fund
Folio No: 88880000 / 03    PAN: ABCDE1234F    KYC: OK
400004-Motilal Oswal Midcap Fund - Direct Plan - Growth (Advisor: DIRECT) Registrar : CAMS
ISIN: INF999K01DD4
Opening Unit Balance: 0.000
15-Apr-2022    Purchase                          1,500.00     15.000     100.000     15.000
20-May-2022    Corporate Action Adjustment - Extraction Failure
25-Jun-2022    Purchase                            500.00      5.000     100.000     20.000
Closing Unit Balance: 20.000
NAV on 27-Aug-2026: INR 120.0000
Total Cost Value: 2,000.00
Valuation on 27-Aug-2026: INR 2,400.00
"""


def test_a_malformed_numberless_row_is_reported_not_silently_dropped():
    cas = parse_cas_text(MALFORMED_ROW_CAS)
    s = cas["folios"][0]["schemes"][0]
    # all THREE rows survive — the malformed one is kept, not vanished
    assert len(s["transactions"]) == 3
    bad = s["transactions"][1]
    assert bad["date"] == date(2022, 5, 20)
    assert bad["partial"] is True
    assert bad["amount"] is None and bad["units"] is None and bad["balance"] is None
    # and it is surfaced in the warnings, not just quietly flagged in the data
    assert any("partial" in w.lower() for w in cas["warnings"])
    # the malformed row correctly did NOT corrupt the reconciliation of the two real rows
    assert s["units_reconcile"]["ok"] is True


def test_parsing_makes_no_network_call_whatsoever():
    # Rule #10 as an executable assertion: the statement never leaves the machine. Any
    # socket use during a parse fails the test rather than quietly phoning home.
    import socket
    real = socket.socket

    class _Blocked(Exception):
        pass

    def _boom(*a, **k):
        raise _Blocked("network access attempted while parsing a CAS")

    socket.socket = _boom
    try:
        cas = parse_cas_text(SYNTHETIC_CAS)
        assert len(cas["folios"]) == 2
    finally:
        socket.socket = real


if __name__ == "__main__":
    import traceback
    n = q = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn(); q += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} passed")
    sys.exit(0 if q == n else 1)
