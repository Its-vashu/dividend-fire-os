"""
Two checks for the text a reader sees.

trade_wording() finds wording that tells a reader to trade, or that sells the dip idea as proven.
hindi_words() finds Hindi words in Latin letters, because the dashboard is in English.

The pages show facts and states ("Outside your limits", "18% below its 52-week high"). Buy or
sell calls on named shares are regulated in India, and the dip idea was tested and falsified.
"""
import html
import re

# Normal uses of the same words: history, theory names and sentences that say "this is no call".
ALLOWED = (
    r"never a buy/sell(?: or direction)? call",
    r"never buy/sell",
    r"no buy/sell(?: call| signal)?s?",
    r"not a (?:buy|sell)[\w /-]*",
    r"buy[- ]and[- ]hold|buy-?&-?hold",
    r"no validated edge|not validated",
)

TRADE_WORDING = (
    r"\b(?:BUY|SELL|EXIT|TRIM|ADD|REPLACE|DEPLOY|ACCUMULATE|AVOID)\b",
    r"(?i:\b(?:buy|sell|exit|trim|deploy|accumulate|book profits?)\s+(?:now|today|more|this|these|it|the dip|dips|immediately)\b)",
    r"(?i:\b(?:strong|best|top|good) (?:buy|sell)s?\b|\bbuy (?:list|signal|zone|alert|call)s?\b|\bsell (?:signal|alert|call)s?\b)",
    r"(?i:\b(?:should|must|time to) (?:buy|sell|exit|trim)\b)",
    r"(?i:\bconviction\b[^\n]{0,12}\d|\d\s*%\s*conviction)",
    r"(?i:\bvalidated (?:dip|edge|play|whitelist|strategy)|\bdip[- ]?(?:hold|idea|edge)?[^\n.]{0,20} is validated)",
    r"(?i:\b(?:mat becho|bech do|becho|kharid(?:o| lo)|abhi le lo)\b)",
)

# Common Hindi words that are not English words too ("me", "to" and "ho" would find English text).
HINDI_WORDS = frozenset("""
    hai hain nahi nahin karo karke kar karna ka ki ke ko mein sirf aur abhi kab kya kitne kitna
    jodo hatao likho dekho dekha dubara yeh ye tum tumhara apna apne apni aapki wala wali jab agar
    phir theek galat raha rahi hua gaya kam zyada thoda saal pichle kamai ya sakta sakte jaankari
""".split())


def visible_text(page: str) -> str:
    """What a reader sees: text plus tooltips, placeholders and confirm questions."""
    page = re.sub(r"(?s)\{#.*?#\}|<!--.*?-->|<(script|style)\b.*?</\1>", " ", page)
    page = re.sub(r"(?s)\{%.*?%\}|\{\{.*?\}\}", " ", page)
    shown_attributes = re.findall(r'(?:title|placeholder|aria-label|alt|hx-confirm|data-confirm)="([^"]*)"', page)
    text = re.sub(r"<[^>]+>", "\n", page) + "\n" + "\n".join(shown_attributes)
    return html.unescape(re.sub(r"[ \t]+", " ", text))


def trade_wording(text: str) -> list:
    """Every phrase in `text` that reads like a trade call, with a few words around it."""
    for phrase in ALLOWED:
        text = re.sub(f"(?i:{phrase})", " ", text)
    found = []
    for pattern in TRADE_WORDING:
        for m in re.finditer(pattern, text):
            around = text[max(0, m.start() - 40):m.end() + 40]
            found.append(" ".join(around.split()))
    return found


def hindi_words(text: str) -> list:
    """The Hindi words in `text`, each one once."""
    return sorted(HINDI_WORDS.intersection(re.findall(r"[a-z]+", text.lower())))
