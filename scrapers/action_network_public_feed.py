"""Fallback for the Action Network scrape: full-game lines from the public scoreboard feed.

The logged-in public-betting page (action_network_scraper_cookies.py) is the main source
because it carries bets % / money %. When the login fails (expired cookies, the
credential login blocked as a bot), this rebuilds the same CSV rows from
api.actionnetwork.com's scoreboard feed, which needs no login: spread, total and
moneyline as the most-quoted line across books, plus ticket/money percentages when the
feed carries them (left blank otherwise). Matchup names, line text and game-time format
match the scraped CSV so the rest of the pipeline reads it unchanged.
"""

import csv
import io
import json
import statistics
import urllib.parse
import urllib.request
from datetime import datetime, timezone

SCOREBOARD = "https://api.actionnetwork.com/web/v2/scoreboard/nfl"
GAMES_URL = "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv"
BOOKS = "15,30,68,69,71,75,79,123"
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Chrome/124.0 Safari/537.36", "Accept": "application/json",
           "Referer": "https://www.actionnetwork.com/nfl/odds"}


def _get(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode()


def week_dates(season, week):
    """Game dates (YYYYMMDD) of the week from the nflverse schedule."""
    text = _get(GAMES_URL, timeout=60)
    return sorted({r["gameday"].replace("-", "") for r in csv.DictReader(io.StringIO(text))
                   if r["season"] == str(season) and r["week"] == str(week) and r["game_type"] == "REG"})


def _mode(vals):
    counts = {v: vals.count(v) for v in vals}
    mid = statistics.median(vals)
    return max(counts, key=lambda v: (counts[v], -abs(v - mid)))


def _fmt_odds(o):
    if o in (None, "", 0):
        return ""
    o = round(float(o))
    return f"+{o}" if o > 0 else str(o)


def _fmt_pt(v):
    v = float(v)
    s = f"{v:g}"
    return f"+{s}" if v > 0 else ("PK" if v == 0 else s)


def _pct(v):
    return "" if v in (None, "") else f"{round(float(v))}%"


def _nickname(team):
    name = team.get("display_name") or team.get("full_name") or team.get("abbr") or ""
    return name.split()[-1] if name else ""


def _quotes(game):
    """{market: {side: [(value, odds, tickets%, money%)]}} for the full game across books."""
    out = {}
    for _book, periods in (game.get("markets") or {}).items():
        event = (periods or {}).get("event") if isinstance(periods, dict) else None
        if not isinstance(event, dict):
            continue
        for market in ("spread", "total", "moneyline"):
            for o in event.get(market) or []:
                side = str(o.get("side", "")).lower()
                info = o.get("bet_info") or {}
                out.setdefault(market, {}).setdefault(side, []).append(
                    (o.get("value"), o.get("odds"), (info.get("tickets") or {}).get("percent"),
                     (info.get("money") or {}).get("percent")))
    return out


def _side(quotes, side, line=None):
    """Median odds (and first non-empty splits) quoted at `line` for one side."""
    qs = [q for q in quotes.get(side, []) if line is None or (q[0] is not None and float(q[0]) == line)]
    odds = [float(q[1]) for q in qs if q[1] not in (None, "", 0)]
    tickets = next((q[2] for q in qs if q[2] is not None), None)
    money = next((q[3] for q in qs if q[3] is not None), None)
    return (statistics.median(odds) if odds else None), tickets, money


def game_rows(game, fetched):
    teams = {t.get("id"): t for t in game.get("teams", []) if isinstance(t, dict)}
    away, home = teams.get(game.get("away_team_id"), {}), teams.get(game.get("home_team_id"), {})
    if not away or not home:
        return []
    matchup = f"{_nickname(away)} @ {_nickname(home)}"
    try:
        start = datetime.fromisoformat(str(game["start_time"]).replace("Z", "+00:00")).astimezone(timezone.utc)
        when = "Final" if str(game.get("status", "")).lower() in ("complete", "closed", "final") else \
            start.strftime("%a %m/%d, ") + start.strftime("%I:%M %p").lstrip("0")
    except (KeyError, ValueError):
        when = ""
    q = _quotes(game)
    rows = []

    def row(market, line, a_tix, h_tix, a_money, h_money):
        bets = f"{_pct(a_tix)} | {_pct(h_tix)}" if a_tix is not None and h_tix is not None else ""
        money = f"{_pct(a_money)} | {_pct(h_money)}" if a_money is not None and h_money is not None else ""
        diff = ""
        if h_tix is not None and h_money is not None:     # same as the page: second side money - bets
            d = round(float(h_money) - float(h_tix))
            diff = f"{d:+d}%"
        rows.append({"Matchup": matchup, "Market": market, "Game Time": when, "Line": line,
                     "Bets %": bets, "Money %": money, "Diff": diff, "Num Bets": "", "Fetched": fetched})

    sp = q.get("spread", {})
    homes = [float(x[0]) for x in sp.get("home", []) if x[0] is not None]
    if homes:
        h = _mode(homes)
        a_odds, a_t, a_m = _side(sp, "away", -h)
        h_odds, h_t, h_m = _side(sp, "home", h)
        row("Spread", f"{_fmt_pt(-h)} ({_fmt_odds(a_odds)}) | {_fmt_pt(h)} ({_fmt_odds(h_odds)})", a_t, h_t, a_m, h_m)
    tot = q.get("total", {})
    overs = [float(x[0]) for x in tot.get("over", []) if x[0] is not None]
    if overs:
        t = _mode(overs)
        o_odds, o_t, o_m = _side(tot, "over", t)
        u_odds, u_t, u_m = _side(tot, "under", t)
        row("Total", f"o{t:g} ({_fmt_odds(o_odds)}) | u{t:g} ({_fmt_odds(u_odds)})", o_t, u_t, o_m, u_m)
    ml = q.get("moneyline", {})
    if ml.get("away") and ml.get("home"):
        a_odds, a_t, a_m = _side(ml, "away")
        h_odds, h_t, h_m = _side(ml, "home")
        if a_odds is not None and h_odds is not None:
            row("Moneyline", f"{_fmt_odds(a_odds)} | {_fmt_odds(h_odds)}", a_t, h_t, a_m, h_m)
    return rows


def fetch_rows(season, week, log=print):
    fetched = datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        dates = week_dates(season, week)
    except Exception as exc:
        log(f"⚠️ Public feed: schedule unavailable ({type(exc).__name__})")
        return []
    rows, seen = [], set()
    for d in dates:
        query = urllib.parse.urlencode({"bookIds": BOOKS, "date": d, "periods": "event"})
        try:
            data = json.loads(_get(f"{SCOREBOARD}?{query}", HEADERS))
        except Exception as exc:
            log(f"⚠️ Public feed {d}: {type(exc).__name__} {exc}")
            continue
        for g in data.get("games") or []:
            if g.get("id") in seen:
                continue
            seen.add(g.get("id"))
            rows.extend(game_rows(g, fetched))
    log(f"📡 Public feed: {len(rows)} rows for {len(seen)} games ({len(dates)} game dates)")
    return rows
