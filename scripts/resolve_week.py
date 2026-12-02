#!/usr/bin/env python3
"""One answer to "which NFL week is this run for?", shared by every workflow.

Order:
  1. --week given (a manual input or a dispatch payload) -> used as is, normalized.
  2. data/current_week.json, when its season matches -> the pipeline's own pointer,
     advanced only by Tuesday's grading (Wf 6). This is the normal answer.
  3. the nflverse schedule -> the earliest week of the season with an unplayed game.
  4. the calendar, on US Eastern time (never the runner's UTC clock) -> last resort.

Season: --season (not "auto"), else current_week.json, else the calendar (Aug-Dec = this
year, Jan-Jul = last year). --preseason-start YYYY-MM-DD makes dates before Week 1 resolve
to PRE1..PRE4 (Wf 1's preseason runs).

Also reports `complete=true|false`: whether every game of the resolved regular-season week
is already final on nflverse (unknown -> false), so a step can treat a finished week as
"nothing to do" instead of an error.

Prints week=/season=/complete= lines and appends them to $GITHUB_OUTPUT when set.
Usage: resolve_week.py [--week W] [--season S] [--preseason-start YYYY-MM-DD] [--no-network]
"""

import argparse
import csv
import io
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
ET = ZoneInfo("America/New_York")
GAMES_URL = "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv"
PLAYOFFS = {19: "WC", 20: "DIV", 21: "CONF", 22: "SB"}


def normalize(week):
    w = str(week).strip()
    if w.endswith(".0"):
        w = w[:-2]
    return w.upper()


def calendar_season(now_et):
    return now_et.year if now_et.month >= 8 else now_et.year - 1


def read_pointer(path):
    try:
        d = json.loads(Path(path).read_text())
        return str(d.get("season") or ""), normalize(d.get("week") or "")
    except (OSError, ValueError):
        return "", ""


def load_schedule(text, season):
    """[(week:int, game_type, gameday:date, final:bool)] for the season."""
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        if r["season"] != str(season) or not r["gameday"]:
            continue
        out.append((int(r["week"]), r["game_type"], date.fromisoformat(r["gameday"]), bool(r["home_score"])))
    return out


def schedule_week(games, today):
    """Earliest week with an unplayed game (regular season numbers, playoffs by name)."""
    open_weeks = sorted({w for w, _t, _d, final in games if not final})
    if not open_weeks:
        return None
    w = open_weeks[0]
    return str(w) if w <= 18 else PLAYOFFS.get(w, "SB")


def week_complete(games, week):
    if not str(week).isdigit():
        return False
    rows = [final for w, t, _d, final in games if w == int(week) and t == "REG"]
    return bool(rows) and all(rows)


def calendar_week(now_et, season, first_game=None, preseason_start=None):
    """Date-based fallback on Eastern time. A week runs Tuesday..Monday."""
    start = first_game or date(season, 9, 10)
    today = now_et.date()
    week1_tue = start - timedelta(days=(start.weekday() - 1) % 7)   # Tuesday on or before the opener
    if today < week1_tue:
        if preseason_start:
            n = max(0, (today - preseason_start).days) // 7 + 1
            return f"PRE{min(n, 4)}"
        return "1"
    raw = (today - week1_tue).days // 7 + 1
    return str(max(1, raw)) if raw <= 18 else PLAYOFFS.get(raw, "SB")


def resolve(week_in=None, season_in=None, pointer_path=None, games_text=None, now=None,
            preseason_start=None):
    now_et = (now or datetime.now(ET)).astimezone(ET)
    p_season, p_week = read_pointer(pointer_path or ROOT / "data" / "current_week.json")
    season = str(season_in) if season_in and str(season_in).lower() != "auto" else (
        p_season or str(calendar_season(now_et)))
    games = load_schedule(games_text, season) if games_text else []
    source = None
    if week_in and str(week_in).strip():
        week, source = normalize(week_in), "input"
    elif p_week and p_season == season:
        week, source = p_week, "current_week.json"
    else:
        week = schedule_week(games, now_et.date()) if games else None
        source = "nflverse schedule" if week else None
        if not week:
            first = min((d for _w, t, d, _f in games if t == "REG"), default=None)
            week, source = calendar_week(now_et, int(season), first, preseason_start), "calendar (ET)"
    return {"week": week, "season": season, "complete": week_complete(games, week), "source": source}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--week", default="")
    ap.add_argument("--season", default="")
    ap.add_argument("--preseason-start", default="")
    ap.add_argument("--no-network", action="store_true")
    args = ap.parse_args()
    games_text = None
    if not args.no_network:
        try:
            with urllib.request.urlopen(GAMES_URL, timeout=60) as resp:
                games_text = resp.read().decode()
        except Exception as exc:
            print(f"nflverse schedule unavailable ({type(exc).__name__}); pointer/calendar only", file=sys.stderr)
    pre = date.fromisoformat(args.preseason_start) if args.preseason_start else None
    r = resolve(args.week, args.season, games_text=games_text, preseason_start=pre)
    lines = [f"week={r['week']}", f"season={r['season']}", f"complete={'true' if r['complete'] else 'false'}"]
    print("\n".join(lines) + f"\n(source: {r['source']})")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
