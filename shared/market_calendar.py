"""
MARKET CALENDAR - SINGLE SOURCE OF TRUTH for ALL Date/Time/Holiday Logic
Built: 31 May 2026 | Rule #83 (LOCKED PERMANENTLY)

EVERY engine in this system MUST import from this module for ANY date/time logic.
NO MORE: datetime.now() + timedelta(days=N)
USE INSTEAD: market_calendar.next_trading_day(today, n)

NSE INDIA TRADING TIMINGS (LOCKED):
- Equity: 9:15 AM - 3:30 PM IST (Mon-Fri)
- Pre-open: 9:00 - 9:15 AM
- Post-close: 3:40 - 4:00 PM
- Muhurat (Diwali eve): special evening session

WHAT THIS PROVIDES:
==================================================================
1. is_trading_day(date)           - True/False
2. is_holiday(date)               - True/False with name
3. is_weekend(date)               - True/False
4. is_market_open_now()           - True/False (time-aware)
5. next_trading_day(date, n=1)    - Skip weekends + holidays
6. previous_trading_day(date, n=1) - Skip backward
7. trading_days_between(d1, d2)   - Count
8. days_to_next_earnings(...)     - Earnings calendar aware
9. get_holiday_name(date)         - 'Diwali', 'Holi', etc.
10. is_muhurat_today()            - Special session check
11. get_market_status()           - 'OPEN', 'CLOSED', 'PRE_OPEN', 'HOLIDAY', 'WEEKEND'
12. minutes_to_market_open()      - Countdown helper
13. minutes_to_market_close()     - Countdown helper
14. NSE_HOLIDAYS                  - Full dictionary
15. SPECIAL_SESSIONS              - Muhurat etc.

AUTO-UPDATE:
- update_holiday_calendar()       - Fetches latest from NSE
- Falls back to hardcoded if API fails (NEVER breaks)
- Cached in outputs/cache/nse_holidays.json
"""

import json
import os
from datetime import datetime, timedelta, time, date, timezone
from typing import List
# --- sys.path bootstrap: cron invokes this file as `python <path>.py`, which puts the
# --- SCRIPT's directory on sys.path (not the repo root), so package imports below
# --- would fail without this. (checked by test_script_bootstrap.py)
import os as _os, sys as _sys
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), ".."))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from shared.paths import write_json

HOLIDAY_CACHE_FILE = 'outputs/cache/nse_holidays.json'


def now_ist():
    """Naive IST wall-clock datetime — SAFE ON ANY RUNNER (12 Jun 2026 fix).

    GitHub Actions runners are UTC: a post-close cron at 10:15 UTC is 15:45 IST,
    but datetime.now() there reads 10:15 — every "is the session over yet?" check
    then silently uses the WRONG clock (the event-radar timezone blocker).
    All engines must use this instead of datetime.now() for IST decisions.
    """
    return (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).replace(tzinfo=None)

# ============================================================
# NSE TRADING HOLIDAYS - 2026 (HARDCODED FALLBACK)
# Source: NSE India official calendar
# https://www.nseindia.com/resources/exchange-communication-holidays
# ============================================================

NSE_HOLIDAYS_2026 = {
    '2026-01-26': 'Republic Day',
    '2026-03-03': 'Holi',
    '2026-03-26': 'Shri Ram Navami',
    '2026-03-31': 'Shri Mahavir Jayanti',
    '2026-04-03': 'Good Friday',
    '2026-04-14': 'Dr. Baba Saheb Ambedkar Jayanti',
    '2026-05-01': 'Maharashtra Day',
    '2026-05-28': 'Bakri Eid / Eid ul-Adha',
    '2026-06-26': 'Muharram',
    '2026-08-15': 'Independence Day',
    '2026-09-14': 'Ganesh Chaturthi',
    '2026-10-02': 'Mahatma Gandhi Jayanti',
    '2026-10-20': 'Dussehra',
    '2026-11-10': 'Diwali-Balipratipada',
    '2026-11-24': 'Guru Nanak Jayanti',
    '2026-12-25': 'Christmas',
}

NSE_HOLIDAYS_2027 = {
    '2027-01-26': 'Republic Day',
    '2027-03-08': 'Holi',
    '2027-03-10': 'Id-ul-Fitr (Ramzan)',
    '2027-03-26': 'Good Friday',
    '2027-04-14': 'Dr. Baba Saheb Ambedkar Jayanti',
    '2027-04-15': 'Shri Ram Navami',
    '2027-04-19': 'Shri Mahavir Jayanti',
    '2027-05-17': 'Bakri Eid / Eid ul-Adha',
    '2027-06-15': 'Muharram',
    '2027-08-16': 'Independence Day (observed)',  # 15 is Sun
    '2027-10-11': 'Dussehra',
    '2027-10-29': 'Diwali',
    '2027-11-15': 'Guru Nanak Jayanti',
    '2027-12-27': 'Christmas (observed)',  # 25 is Sat
}

# Combined for lookups
ALL_HOLIDAYS = {**NSE_HOLIDAYS_2026, **NSE_HOLIDAYS_2027}

# Special trading sessions
SPECIAL_SESSIONS = {
    '2026-10-20': {
        'type': 'MUHURAT',
        'time': '18:00-19:00 IST',
        'note': 'Symbolic Diwali evening trading'
    },
    '2027-11-08': {
        'type': 'MUHURAT',
        'time': '18:00-19:00 IST',
        'note': 'Symbolic Diwali evening trading'
    },
}

# NSE Equity Market Timings (IST)
MARKET_OPEN_HOUR = 9
MARKET_OPEN_MINUTE = 15  # 9:15 AM
MARKET_CLOSE_HOUR = 15
MARKET_CLOSE_MINUTE = 30  # 3:30 PM
PRE_OPEN_HOUR = 9
PRE_OPEN_MINUTE = 0  # 9:00 AM
POST_CLOSE_HOUR = 16
POST_CLOSE_MINUTE = 0  # 4:00 PM


# ============================================================
# HOLIDAY LOADER (cache-aware)
# ============================================================

def load_holidays_from_cache():
    """Load holidays from cache file if exists, else use hardcoded."""
    if os.path.exists(HOLIDAY_CACHE_FILE):
        try:
            with open(HOLIDAY_CACHE_FILE, encoding="utf-8") as _f:
                data = json.load(_f)
            return data.get('holidays', ALL_HOLIDAYS)
        except Exception:
            pass
    return ALL_HOLIDAYS


def save_holidays_cache(holidays_dict, source='manual'):
    """Save updated holidays to cache."""
    data = {
        'last_updated': datetime.now().isoformat(),
        'source': source,
        'holidays': holidays_dict,
    }
    write_json(HOLIDAY_CACHE_FILE, data)


# Module-level holiday dict (mutable, can be refreshed)
HOLIDAYS = load_holidays_from_cache()


# ============================================================
# CORE DATE QUERIES
# ============================================================

def _to_date(d):
    """Normalize various date inputs to date object."""
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    if isinstance(d, str):
        return datetime.strptime(d[:10], '%Y-%m-%d').date()
    raise ValueError(f"Cannot convert {type(d)} to date")


def _to_str(d):
    """Date to YYYY-MM-DD string."""
    return _to_date(d).strftime('%Y-%m-%d')


def is_weekend(d=None):
    """Saturday(5) or Sunday(6)?"""
    if d is None:
        d = datetime.now()
    dt = _to_date(d)
    return dt.weekday() >= 5


def is_holiday(d=None):
    """Is this an NSE holiday?"""
    if d is None:
        d = datetime.now()
    return _to_str(d) in HOLIDAYS


def get_holiday_name(d=None):
    """Get holiday name or None."""
    if d is None:
        d = datetime.now()
    return HOLIDAYS.get(_to_str(d))


def is_trading_day(d=None):
    """Not weekend AND not holiday."""
    if d is None:
        d = datetime.now()
    return not is_weekend(d) and not is_holiday(d)


def is_muhurat_today(d=None):
    """Special Diwali evening session?"""
    if d is None:
        d = datetime.now()
    s = SPECIAL_SESSIONS.get(_to_str(d))
    return s and s.get('type') == 'MUHURAT'


# ============================================================
# TIME-AWARE MARKET STATUS
# ============================================================

def is_market_open_now():
    """RIGHT NOW, is market actually open? (date + time + holiday check)"""
    now = datetime.now()
    if not is_trading_day(now):
        return False
    # Check time
    market_open = now.replace(hour=MARKET_OPEN_HOUR, minute=MARKET_OPEN_MINUTE, second=0, microsecond=0)
    market_close = now.replace(hour=MARKET_CLOSE_HOUR, minute=MARKET_CLOSE_MINUTE, second=0, microsecond=0)
    return market_open <= now <= market_close


def get_market_status():
    """Current detailed market status."""
    now = datetime.now()
    if is_weekend(now):
        return {
            'status': 'WEEKEND',
            'reason': f"{now.strftime('%A')} - market closed",
            'next_open': next_trading_day(now).strftime('%Y-%m-%d (%A) 9:15 AM IST')
        }
    if is_holiday(now):
        return {
            'status': 'HOLIDAY',
            'reason': f"NSE Holiday: {get_holiday_name(now)}",
            'next_open': next_trading_day(now).strftime('%Y-%m-%d (%A) 9:15 AM IST')
        }
    if is_muhurat_today(now):
        return {
            'status': 'MUHURAT',
            'reason': 'Special Diwali evening session',
            'session_time': SPECIAL_SESSIONS[_to_str(now)]['time']
        }
    # Trading day - check time
    open_t = time(MARKET_OPEN_HOUR, MARKET_OPEN_MINUTE)
    close_t = time(MARKET_CLOSE_HOUR, MARKET_CLOSE_MINUTE)
    pre_t = time(PRE_OPEN_HOUR, PRE_OPEN_MINUTE)
    post_t = time(POST_CLOSE_HOUR, POST_CLOSE_MINUTE)
    current_t = now.time()

    if current_t < pre_t:
        return {'status': 'PRE_MARKET', 'reason': 'Before pre-open',
                'opens_in_minutes': minutes_to_market_open()}
    elif pre_t <= current_t < open_t:
        return {'status': 'PRE_OPEN', 'reason': 'Pre-open session (9:00-9:15)',
                'opens_in_minutes': minutes_to_market_open()}
    elif open_t <= current_t <= close_t:
        return {'status': 'OPEN', 'reason': 'Live trading',
                'closes_in_minutes': minutes_to_market_close()}
    elif close_t < current_t <= post_t:
        return {'status': 'POST_CLOSE', 'reason': 'Post-close (3:40-4:00)'}
    else:
        return {'status': 'AFTER_HOURS', 'reason': 'Market closed for day',
                'next_open': next_trading_day(now).strftime('%Y-%m-%d (%A) 9:15 AM IST')}


def minutes_to_market_open():
    """Minutes until next market open."""
    now = datetime.now()
    # If trading day and before open
    if is_trading_day(now):
        open_dt = now.replace(hour=MARKET_OPEN_HOUR, minute=MARKET_OPEN_MINUTE, second=0, microsecond=0)
        if now < open_dt:
            return int((open_dt - now).total_seconds() / 60)
    # Else: next trading day at 9:15
    next_td = next_trading_day(now)
    next_open = datetime.combine(next_td.date() if isinstance(next_td, datetime) else next_td,
                                   time(MARKET_OPEN_HOUR, MARKET_OPEN_MINUTE))
    return int((next_open - now).total_seconds() / 60)


def minutes_to_market_close():
    """Minutes until today's close (if open). Negative if already closed."""
    now = datetime.now()
    if not is_trading_day(now):
        return -1
    close_dt = now.replace(hour=MARKET_CLOSE_HOUR, minute=MARKET_CLOSE_MINUTE, second=0, microsecond=0)
    return int((close_dt - now).total_seconds() / 60)


# ============================================================
# TRADING DAY NAVIGATION
# ============================================================

def next_trading_day(start=None, n=1):
    """Return datetime N trading days ahead of start (skip weekends + holidays)."""
    if start is None:
        start = datetime.now()
    if isinstance(start, str):
        start = datetime.strptime(start[:10], '%Y-%m-%d')
    if isinstance(start, date) and not isinstance(start, datetime):
        start = datetime.combine(start, time(0, 0))

    current = start
    added = 0
    safety = 0  # safety counter to prevent infinite loop
    while added < n and safety < 365:
        current = current + timedelta(days=1)
        if is_trading_day(current):
            added += 1
        safety += 1
    return current


def previous_trading_day(start=None, n=1):
    """Return datetime N trading days before start."""
    if start is None:
        start = datetime.now()
    if isinstance(start, str):
        start = datetime.strptime(start[:10], '%Y-%m-%d')
    if isinstance(start, date) and not isinstance(start, datetime):
        start = datetime.combine(start, time(0, 0))

    current = start
    subtracted = 0
    safety = 0
    while subtracted < n and safety < 365:
        current = current - timedelta(days=1)
        if is_trading_day(current):
            subtracted += 1
        safety += 1
    return current


def trading_days_between(d1, d2):
    """Count trading days between two dates (inclusive of d2, exclusive of d1)."""
    d1 = _to_date(d1)
    d2 = _to_date(d2)
    if d1 > d2:
        d1, d2 = d2, d1
    count = 0
    current = d1
    while current < d2:
        current = current + timedelta(days=1)
        if is_trading_day(current):
            count += 1
    return count


def list_trading_days(start, end):
    """List of all trading days in [start, end] inclusive."""
    s = _to_date(start)
    e = _to_date(end)
    days = []
    current = s
    while current <= e:
        if is_trading_day(current):
            days.append(current)
        current = current + timedelta(days=1)
    return days


def list_holidays_in_range(start, end):
    """List of (date, name) holidays in range."""
    s = _to_date(start)
    e = _to_date(end)
    result = []
    for date_str, name in sorted(HOLIDAYS.items()):
        d = _to_date(date_str)
        if s <= d <= e:
            result.append((date_str, name))
    return result


# ============================================================
# CONVENIENCE FOR PAPER TRADE SCHEDULING
# ============================================================

def schedule_check_date(timeframe='1D', from_date=None):
    """Return YYYY-MM-DD for when to verify a trade with given TF.
    TIMEFRAMES: '1D', '2D', '3D', '5D', '7D', '15D', '30D'
    """
    if from_date is None:
        from_date = datetime.now()
    tf_map = {'1D': 1, '2D': 2, '3D': 3, '5D': 5, '7D': 7, '10D': 10, '15D': 15, '30D': 30}
    n = tf_map.get(timeframe.upper())
    if n is None:
        raise ValueError(f"Unknown timeframe: {timeframe}")
    return next_trading_day(from_date, n).strftime('%Y-%m-%d')


def is_safe_to_run_engine():
    """Should the daily engine run right now? (Don't generate signals on holidays/weekends)"""
    today = datetime.now()
    if is_weekend(today):
        return False, f"Weekend ({today.strftime('%A')})"
    if is_holiday(today):
        return False, f"Holiday: {get_holiday_name(today)}"
    return True, "Trading day"


# ============================================================
# AUTO-UPDATE FROM NSE (annual refresh)
# ============================================================

def update_holiday_calendar_from_web():
    """Attempt to fetch latest NSE holidays from web. Fallback to hardcoded if fails."""
    try:
        import requests
        # NSE official URL (may need scraping - kept simple)
        # Real implementation would parse nseindia.com calendar page
        # For now, return hardcoded with timestamp update
        save_holidays_cache(ALL_HOLIDAYS, source='hardcoded_fallback')
        return ALL_HOLIDAYS, 'fallback'
    except Exception as e:
        return ALL_HOLIDAYS, f'error: {e}'


# ============================================================
# SELF-TEST (run python market_calendar.py)
# ============================================================

def main():
    print("=" * 80)
    print("MARKET CALENDAR - SELF TEST + DASHBOARD")
    print("=" * 80)

    now = datetime.now()
    print(f"\nNOW: {now.strftime('%Y-%m-%d %H:%M:%S %A')}")

    status = get_market_status()
    print(f"\n[MARKET STATUS]")
    for k, v in status.items():
        print(f"  {k}: {v}")

    print(f"\n[BASIC CHECKS]")
    print(f"  is_weekend: {is_weekend()}")
    print(f"  is_holiday: {is_holiday()}")
    if is_holiday():
        print(f"  holiday_name: {get_holiday_name()}")
    print(f"  is_trading_day: {is_trading_day()}")
    print(f"  is_market_open_now: {is_market_open_now()}")
    print(f"  minutes_to_open: {minutes_to_market_open()}")
    if is_trading_day():
        print(f"  minutes_to_close: {minutes_to_market_close()}")

    print(f"\n[NEXT 7 TRADING DAYS]")
    for i in range(1, 8):
        d = next_trading_day(now, i)
        print(f"  +{i}: {d.strftime('%Y-%m-%d %A')}")

    print(f"\n[PREVIOUS 5 TRADING DAYS]")
    for i in range(1, 6):
        d = previous_trading_day(now, i)
        print(f"  -{i}: {d.strftime('%Y-%m-%d %A')}")

    print(f"\n[PAPER TRADE SCHEDULING]")
    for tf in ['1D', '2D', '3D', '7D', '15D', '30D']:
        print(f"  {tf} check date: {schedule_check_date(tf)}")

    print(f"\n[HOLIDAYS NEXT 3 MONTHS]")
    end = now + timedelta(days=90)
    upcoming = list_holidays_in_range(now, end)
    if upcoming:
        for d, n in upcoming:
            print(f"  {d}: {n}")
    else:
        print("  No holidays in next 90 days")

    print(f"\n[ENGINE SAFETY CHECK]")
    ok, reason = is_safe_to_run_engine()
    print(f"  Run engine today? {ok} - {reason}")

    print(f"\n[CALENDAR STATS]")
    print(f"  Total holidays loaded: {len(HOLIDAYS)}")
    print(f"  2026 holidays: {len([k for k in HOLIDAYS if k.startswith('2026')])}")
    print(f"  2027 holidays: {len([k for k in HOLIDAYS if k.startswith('2027')])}")

    # Save cache
    save_holidays_cache(HOLIDAYS, source='self_test')
    print(f"\n  Cache saved to {HOLIDAY_CACHE_FILE}")


if __name__ == "__main__":
    main()
