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
import os
import sys
import statistics
import urllib.parse
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "analyzers"))
from nfl_common import canonical_team  # noqa: E402

SCOREBOARD = "https://api.actionnetwork.com/web/v2/scoreboard/nfl"
GAMES_URL = "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv"
BOOKS = "15,30,68,69,71,75,79,123"
CONSENSUS_BOOK = "15"
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Chrome/124.0 Safari/537.36", "Accept": "application/json",
           "Referer": "https://www.actionnetwork.com/nfl/odds"}


def _get(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode()


def week_schedule(season, week):
    """{(away_tla, home_tla): (gameday YYYYMMDD, played)} for the week, from nflverse."""
    text = _get(GAMES_URL, timeout=60)
    return {(_tla(r["away_team"]), _tla(r["home_team"])): (r["gameday"].replace("-", ""), bool(r["home_score"]))
            for r in csv.DictReader(io.StringIO(text))
            if r["season"] == str(season) and r["week"] == str(week) and r["game_type"] == "REG"}


def _tla(team):
    return canonical_team(team) or str(team).upper()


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
    """{market: {side: [(book, value, odds, tickets%, money%, tickets)]}} for the full game across books."""
    out = {}
    for book, periods in (game.get("markets") or {}).items():
        event = (periods or {}).get("event") if isinstance(periods, dict) else None
        if not isinstance(event, dict):
            continue
        for market in ("spread", "total", "moneyline"):
            for o in event.get(market) or []:
                side = str(o.get("side", "")).lower()
                info = o.get("bet_info") or {}
                tix, money = info.get("tickets") or {}, info.get("money") or {}
                out.setdefault(market, {}).setdefault(side, []).append(
                    (str(book), o.get("value"), o.get("odds"), tix.get("percent"), money.get("percent"),
                     tix.get("value")))
    return out


def _odds(quotes, side, line=None):
    """Median odds quoted at `line` for one side."""
    qs = [q for q in quotes.get(side, []) if line is None or (q[1] is not None and float(q[1]) == line)]
    odds = [float(q[2]) for q in qs if q[2] not in (None, "", 0)]
    return statistics.median(odds) if odds else None


def _splits(quotes, a, b):
    """Bets % / money % / ticket count for sides a and b from one book (Action Network's
    consensus book 15 first). A book with 0% on both sides carries no splits."""
    books = {}
    for side in (a, b):
        for q in quotes.get(side, []):
            books.setdefault(q[0], {})[side] = q
    order = sorted(books, key=lambda bk: (bk != CONSENSUS_BOOK, bk))
    for bk in order:
        qa, qb = books[bk].get(a), books[bk].get(b)
        if not qa or not qb or None in (qa[3], qb[3], qa[4], qb[4]):
            continue
        if float(qa[3]) + float(qb[3]) == 0 or float(qa[4]) + float(qb[4]) == 0:
            continue
        count = (qa[5] or 0) + (qb[5] or 0)
        return qa[3], qb[3], qa[4], qb[4], (f"{int(count):,}" if count else "")
    return None, None, None, None, ""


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

    def row(market, line, sides):
        a_tix, h_tix, a_money, h_money, count = _splits(q.get(market.lower(), {}), *sides)
        bets = f"{_pct(a_tix)} | {_pct(h_tix)}" if a_tix is not None else ""
        money = f"{_pct(a_money)} | {_pct(h_money)}" if a_money is not None else ""
        # same as the page: second side's money % minus its bets %
        diff = f"{round(float(h_money) - float(h_tix)):+d}%" if h_money is not None else ""
        rows.append({"Matchup": matchup, "Market": market, "Game Time": when, "Line": line,
                     "Bets %": bets, "Money %": money, "Diff": diff, "Num Bets": count, "Fetched": fetched})

    sp = q.get("spread", {})
    homes = [float(x[1]) for x in sp.get("home", []) if x[1] is not None]
    if homes:
        h = _mode(homes)
        row("Spread", f"{_fmt_pt(-h)} ({_fmt_odds(_odds(sp, 'away', -h))}) | {_fmt_pt(h)} "
                      f"({_fmt_odds(_odds(sp, 'home', h))})", ("away", "home"))
    tot = q.get("total", {})
    overs = [float(x[1]) for x in tot.get("over", []) if x[1] is not None]
    if overs:
        t = _mode(overs)
        row("Total", f"o{t:g} ({_fmt_odds(_odds(tot, 'over', t))}) | u{t:g} ({_fmt_odds(_odds(tot, 'under', t))})",
            ("over", "under"))
    ml = q.get("moneyline", {})
    a_odds, h_odds = _odds(ml, "away"), _odds(ml, "home")
    if a_odds is not None and h_odds is not None:
        row("Moneyline", f"{_fmt_odds(a_odds)} | {_fmt_odds(h_odds)}", ("away", "home"))
    return rows


def fetch_rows(season, week, log=print):
    """(rows, problems, unplayed). Problems lists every scheduled unplayed game missing a market or splits."""
    fetched = datetime.now().strftime("%Y-%m-%d %H:%M")
    sched = week_schedule(season, week)
    rows, seen = [], {}
    for d in sorted({day for day, _ in sched.values()}):
        query = urllib.parse.urlencode({"bookIds": BOOKS, "date": d, "periods": "event"})
        data = json.loads(_get(f"{SCOREBOARD}?{query}", HEADERS))
        for g in data.get("games") or []:
            teams = {t.get("id"): t for t in g.get("teams", []) if isinstance(t, dict)}
            key = (_tla((teams.get(g.get("away_team_id")) or {}).get("abbr")),
                   _tla((teams.get(g.get("home_team_id")) or {}).get("abbr")))
            if key not in sched or key in seen:
                continue
            seen[key] = game_rows(g, fetched)
            rows.extend(seen[key])
    problems = []
    for key, (_day, played) in sorted(sched.items()):
        if played:
            continue
        got = {r["Market"]: r for r in seen.get(key, [])}
        for market in ("Spread", "Total", "Moneyline"):
            if market not in got:
                problems.append(f"{key[0]}@{key[1]} {market}: no line")
            elif not got[market]["Money %"]:
                problems.append(f"{key[0]}@{key[1]} {market}: no bets/money %")
    log(f"📡 Public feed: {len(rows)} rows for {len(seen)} of {len(sched)} scheduled games")
    return rows, problems, sum(1 for _d, played in sched.values() if not played)


COLUMNS = ["Matchup", "Market", "Game Time", "Line", "Bets %", "Money %", "Diff", "Num Bets", "Fetched"]


def main():
    """Write data/action_all_markets_<date>_.csv. Exit 1 (writing nothing) unless every
    unplayed game of the week has a spread, total and moneyline with bets/money %."""
    if len(sys.argv) < 2 or not sys.argv[1].isdigit():
        print("Public feed: regular-season week number required")
        sys.exit(1)
    week = int(sys.argv[1])
    try:
        season = int(json.load(open("data/current_week.json"))["season"])
    except Exception:
        now = datetime.now()
        season = now.year if now.month >= 8 else now.year - 1
    try:
        rows, problems, unplayed = fetch_rows(season, week)
    except Exception as exc:
        print(f"❌ Public feed unavailable: {type(exc).__name__} {exc}")
        sys.exit(1)
    if not unplayed:
        # Tuesday before grading advances the week: every game is final, nothing left to price.
        print(f"Week {week}: every game is final, no lines to scrape; keeping the last scrape")
        sys.exit(0)
    if problems or not rows:
        print("❌ Public feed incomplete, nothing written:")
        for p in problems or ["no rows"]:
            print("   ", p)
        sys.exit(1)
    os.makedirs("data", exist_ok=True)
    out = f"data/action_all_markets_{datetime.now().strftime('%Y-%m-%d_')}.csv"
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    print(f"✅ Saved {len(rows)} rows to {out} (all unplayed games have lines and splits)")


if __name__ == "__main__":
    main()
