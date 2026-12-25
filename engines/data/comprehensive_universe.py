"""
COMPREHENSIVE UNIVERSE - All Sectors, All Caps, All Tiers
Built: 25 May 2026

Covers every sector across large, mid and small caps.

Categories:
- LARGE_CAP_PREMIUM (Nifty 50 quality)
- LARGE_CAP_VALUE (Nifty 50 cyclicals)
- MID_CAP_PREMIUM (quality midcaps)
- MID_CAP_GROWTH (growth midcaps)
- SMALL_CAP_QUALITY
- SMALL_CAP_SPECULATIVE
- LUXURY (premium consumer)
- PSU (govt owned)
- DEFENSE
- IT_SERVICES
- BANKING
- METALS
- ENERGY
- PHARMA
- AUTO
- FMCG
- INFRA
- REALTY
- TELECOM
- CHEMICALS
"""

UNIVERSE = {
    'LARGE_CAP_PREMIUM': [
        'RELIANCE', 'TCS', 'HDFCBANK', 'INFY', 'HINDUNILVR', 'ICICIBANK',
        'ITC', 'SBIN', 'BHARTIARTL', 'KOTAKBANK', 'LT', 'BAJFINANCE',
        'ASIANPAINT', 'MARUTI', 'AXISBANK', 'NESTLEIND', 'TITAN', 'HCLTECH',
    ],
    'LARGE_CAP_VALUE': [
        'NTPC', 'POWERGRID', 'TATASTEEL', 'JSWSTEEL', 'COALINDIA', 'ONGC',
        'IOC', 'BPCL', 'GAIL', 'HINDPETRO', 'HINDALCO', 'TATAMOTORS',
        'M&M', 'TECHM', 'WIPRO', 'SUNPHARMA', 'DIVISLAB', 'EICHERMOT',
    ],
    'MID_CAP_PREMIUM': [
        'PERSISTENT', 'BALKRISIND', 'COROMANDEL', 'CUMMINSIND', 'PIIND',
        'PAGEIND', 'HONAUT', 'ASTRAL', 'POLYCAB', 'HAVELLS',
        'SRF', 'MFSL', 'AUROPHARMA', 'BOSCHLTD', 'MOTHERSON',
        'COFORGE', 'MPHASIS', 'LTTS', 'CYIENT', 'OFSS',
    ],
    'MID_CAP_GROWTH': [
        'DIXON', 'KEI', 'TATAELXSI', 'KPITTECH', 'DEEPAKNTR',
        'JINDALSTEL', 'NMDC', 'NATIONALUM', 'HINDCOPPER', 'HINDZINC',
        'VEDL', 'ABCAPITAL', 'CHOLAFIN', 'SHRIRAMFIN', 'LICHSGFIN',
        'IDFCFIRSTB', 'AUBANK', 'BANDHANBNK', 'FEDERALBNK', 'BAJAJHLDNG',
    ],
    'SMALL_CAP_QUALITY': [
        'RAILTEL', 'IRCON', 'IRFC', 'BDL', 'GRSE', 'COCHINSHIP',
        'MAZDOCK', 'NBCC', 'JKCEMENT', 'KAJARIACER', 'CARBORUNIV',
        'TIINDIA', 'GUJGASLTD', 'SCHAEFFLER',
    ],
    'SMALL_CAP_SPECULATIVE': [
        'SUZLON', 'YESBANK', 'IDEA', 'JPPOWER', 'IRB', 'BHEL',
        'IFCI', 'IOB', 'PNB', 'CANBK', 'BANKBARODA', 'UCO',
    ],
    'LUXURY_PREMIUM': [
        'TITAN', 'TRENT', 'DLF', 'GODREJPROP', 'OBEROIRLTY', 'PHOENIXLTD',
        'PRESTIGE', 'LODHA', 'INDHOTEL', 'JUBLFOOD', 'WESTLIFE', 'BURGERKING',
        'DEVYANI', 'SAPPHIRE', 'MAKEMYTRIP', 'NAUKRI', 'PVRINOX',
        'ETERNAL', 'POLICYBZR', 'NYKAA',
    ],
    'PSU_HEAVY': [
        'COALINDIA', 'ONGC', 'NTPC', 'POWERGRID', 'GAIL', 'IOC', 'BPCL',
        'HINDPETRO', 'PFC', 'RECLTD', 'SBIN', 'BHEL', 'NMDC', 'OIL', 'NHPC',
        'PNB', 'BANKBARODA', 'CANBK', 'IRCON', 'RAILTEL', 'IRFC',
        'CONCOR', 'SAIL', 'HINDCOPPER',
    ],
    'DEFENSE': [
        'HAL', 'BEL', 'BDL', 'MAZDOCK', 'COCHINSHIP', 'GRSE', 'SOLARINDS',
        'BHEL', 'BHARATFORG',
    ],
    'IT_SERVICES': [
        'TCS', 'INFY', 'HCLTECH', 'WIPRO', 'TECHM', 'PERSISTENT',
        'COFORGE', 'MPHASIS', 'LTTS', 'OFSS', 'CYIENT', 'TATAELXSI',
        'KPITTECH', 'ZENSARTECH', 'BSOFT',
    ],
    'BANKING_PVT': [
        'HDFCBANK', 'ICICIBANK', 'KOTAKBANK', 'AXISBANK', 'INDUSINDBK',
        'IDFCFIRSTB', 'FEDERALBNK', 'BANDHANBNK', 'AUBANK', 'YESBANK',
        'RBLBANK', 'BAJFINANCE', 'BAJAJFINSV', 'CHOLAFIN', 'SHRIRAMFIN',
    ],
    'BANKING_PSU': [
        'SBIN', 'PNB', 'BANKBARODA', 'CANBK', 'IOB', 'UCO',
        'INDIANB', 'MAHABANK', 'UNIONBANK',
    ],
    'METALS': [
        'TATASTEEL', 'JSWSTEEL', 'HINDALCO', 'JINDALSTEL', 'VEDL',
        'NMDC', 'NATIONALUM', 'HINDCOPPER', 'HINDZINC', 'SAIL',
    ],
    'ENERGY_OIL': [
        'RELIANCE', 'ONGC', 'IOC', 'BPCL', 'HINDPETRO', 'GAIL',
        'OIL', 'PETRONET', 'GUJGASLTD', 'IGL',
    ],
    'PHARMA': [
        'SUNPHARMA', 'DRREDDY', 'CIPLA', 'DIVISLAB', 'AUROPHARMA',
        'LUPIN', 'BIOCON', 'ALKEM', 'GLENMARK', 'IPCALAB',
        'TORNTPHARM', 'MANKIND', 'ZYDUSLIFE',
    ],
    'AUTO': [
        'MARUTI', 'TATAMOTORS', 'M&M', 'EICHERMOT', 'BAJAJ-AUTO',
        'HEROMOTOCO', 'TVSMOTOR', 'ASHOKLEY', 'ESCORTS', 'MOTHERSON',
        'BHARATFORG', 'BALKRISIND', 'EXIDEIND',
    ],
    'FMCG': [
        'HINDUNILVR', 'ITC', 'NESTLEIND', 'BRITANNIA', 'COLPAL',
        'DABUR', 'MARICO', 'GODREJCP', 'TATACONSUM', 'UNITDSPR',
        'UBL', 'VBL', 'PIDILITIND',
    ],
    'INFRA': [
        'LT', 'GMRAIRPORT', 'ADANIPORTS', 'ADANIENT', 'IRB',
        'NBCC', 'KEC', 'KAJARIACER', 'ULTRACEMCO', 'SHREECEM',
        'AMBUJACEM', 'ACC', 'JKCEMENT',
    ],
    'REALTY': [
        'DLF', 'GODREJPROP', 'OBEROIRLTY', 'PHOENIXLTD', 'PRESTIGE',
        'LODHA', 'SOBHA', 'BRIGADE', 'SUNTECK',
    ],
    'TELECOM': [
        'BHARTIARTL', 'IDEA', 'INDUSTOWER', 'TATACOMM',
    ],
    'CHEMICALS': [
        'PIDILITIND', 'SRF', 'PIIND', 'COROMANDEL', 'DEEPAKNTR',
        'AARTIIND', 'TATACHEM', 'NAVINFLUOR', 'CLEAN',
    ],
    'POWER': [
        'NTPC', 'POWERGRID', 'TATAPOWER', 'NHPC', 'JSWENERGY',
        'PFC', 'RECLTD', 'CESC', 'JPPOWER', 'TORNTPOWER',
    ],
    'CONSUMER_DURABLES': [
        'HAVELLS', 'CROMPTON', 'WHIRLPOOL', 'TITAN', 'VOLTAS',
        'BLUESTARCO', 'DIXON', 'POLYCAB', 'KEI', 'BAJAJELEC',
    ],
}


def get_all_unique():
    """Get all unique stocks across categories"""
    all_stocks = set()
    for cat, stocks in UNIVERSE.items():
        all_stocks.update(stocks)
    return sorted(list(all_stocks))


# Buckets that are quality (large/mid premium+value+growth + clean small-caps).
# SMALL_CAP_SPECULATIVE is deliberately EXCLUDED (penny / PSU-bank / operator names
# like IDEA, YESBANK, JPPOWER, IFCI, UCO — barred by Rule #5 manipulation-defense
# + yield-trap risk). One source of truth: derive the screen universe from here,
# never a hand-copied second list.
QUALITY_BUCKETS = [
    'LARGE_CAP_PREMIUM', 'LARGE_CAP_VALUE',
    'MID_CAP_PREMIUM', 'MID_CAP_GROWTH', 'SMALL_CAP_QUALITY',
]


def get_quality_subset():
    """Broad-but-quality scan universe (~90 names across every sector), used by the
    deep-value alert engine. Union of the quality buckets MINUS the speculative
    bucket (defence-in-depth so an operator/penny name can never leak in)."""
    out = set()
    for b in QUALITY_BUCKETS:
        out.update(UNIVERSE.get(b, []))
    out -= set(UNIVERSE.get('SMALL_CAP_SPECULATIVE', []))
    return sorted(out)


def get_by_category(category):
    return UNIVERSE.get(category, [])


def get_categories():
    return list(UNIVERSE.keys())


if __name__ == "__main__":
    all_unique = get_all_unique()
    print(f"Total unique stocks: {len(all_unique)}")
    print(f"Total categories: {len(UNIVERSE)}")
    for cat in UNIVERSE:
        print(f"  {cat}: {len(UNIVERSE[cat])} stocks")
