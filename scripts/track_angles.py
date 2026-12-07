#!/usr/bin/env python3
"""Pre-registered angle tracker: list this week's angle plays and grade every angle on results.

Each angle below was found in the Dec 3 2026 research (see CLAUDE.md) and is fixed here
before it is graded live. Results count as LIVE only for games kicking off after LIVE_SINCE;
earlier 2026 games are shown separately as in-sample. An angle earns a place in a model
input only if it holds up live (>52.4% at -110) over the rest of the season and playoffs.

  contender_vs_bad   Weeks 13+: team with win% >= .60 vs a team <= .30 (records entering
                     the game, 9+ games) -> the contender against the spread
  final_week_top     last regular-season week: team >= .75 that is favored -> that team ATS
  hot_over_under     Weeks 8+: at least one team going over >= 65% of its games (5+) -> Under
                     (graded separately for one and for two such teams)
  mnf_dog            Monday night underdog ATS
  mnf_under          Monday night Under
  yahoo_crowd_fade   Yahoo pick'em spread view: the side most of the crowd took ATS -> the
                     other side, at Yahoo's spread
  public_70_75       spread side holding 70-75% of bets (last pregame Action Network split)
                     -> the other side (pre-registered watch from the 1%-band study)
  dog_implied_16_18  underdog's implied points (total/2 - spread/2) in [16, 18) -> the underdog
                     ATS (2003-2025: 53.5%, n=1,071; 54% / 52% by era). Added Dec 6 2026, live from then.

Lines: closing spread/total from nflverse (consensus) for every angle except the Yahoo one.

Data this script keeps (committed):
  data/yahoo_pickem_{season}.csv     Yahoo pick distribution, all four views, per week
                                      (--fetch-yahoo; Yahoo answers GitHub runners, not Claude sessions)
  data/public_splits_{season}.csv    last pregame Action Network bets/money % per game and market
Writes data/backtests/angle_tracker_{season}.json.

Usage: track_angles.py [--season 2026] [--games games.csv] [--fetch-yahoo]
"""

import argparse
import csv
import glob
import html as H
import io
import json
import math
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analyzers"))
from nfl_common import canonical_team  # noqa: E402

ET = ZoneInfo("America/New_York")
LIVE_SINCE = datetime(2026, 12, 3, tzinfo=ET)
LIVE_SINCE_BY_ANGLE = {"dog_implied_16_18": datetime(2026, 12, 6, 21, 0, tzinfo=ET)}   # added later
GAMES_URL = "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv"
YAHOO_URL = "https://football.fantasysports.yahoo.com/pickem/pickdistribution?gid=&week={week}&type={type}"
YAHOO_TYPES = {"su": "", "s": "s", "c": "c", "sc": "sc"}
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
NFLVERSE = {"LA": "LAR", "WSH": "WAS", "OAK": "LV", "SD": "LAC", "STL": "LAR"}
YAHOO_FIELDS = ["week", "type", "fav", "fav_pct", "dog", "dog_pct", "fav_conf", "dog_conf", "spread", "fetched_at"]
SPLIT_FIELDS = ["week", "matchup_key", "market", "bets_first", "money_first", "line", "captured_at"]

ANGLES = {
    "contender_vs_bad": "Weeks 13+: contender (>= .60) vs bad team (<= .30) -> contender ATS",
    "final_week_top": "Final week: team >= .75 and favored -> that team ATS",
    "hot_over_under_1": "Weeks 8+: one team going over >= 65% -> Under",
    "hot_over_under_2": "Weeks 8+: both teams going over >= 65% -> Under",
    "mnf_dog": "Monday night underdog ATS",
    "mnf_under": "Monday night Under",
    "yahoo_crowd_fade": "Fade Yahoo's spread-view crowd side (at Yahoo's spread)",
    "public_70_75": "Fade the spread side holding 70-75% of bets",
    "dog_implied_16_18": "Underdog expected to score 16-18 (total/2 - spread/2) -> underdog ATS",
}


def tla(x):
    return NFLVERSE.get(x, x)


def http(url, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


# ── data capture ─────────────────────────────────────────────────────────────

def parse_yahoo(page):
    body = page[page.find("<body"):]
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", body, flags=re.S)
    toks = [t for t in (H.unescape(x).strip() for x in re.split(r"<[^>]+>", text)) if t]
    out = []
    for i, x in enumerate(toks):
        if x != "Favorite Pick Percentage":
            continue
        j = toks.index("Underdog Pick Percentage", i)
        k = toks.index("Avg. Confidence", j)
        r = toks.index("Record", k)
        pts = next((toks[m] for m in range(r, min(r + 6, len(toks))) if toks[m].endswith("pts")), "")
        out.append({"fav": canonical_team(toks[j + 2]), "fav_pct": toks[i + 1].rstrip("%"),
                    "dog": canonical_team(toks[j + 3]), "dog_pct": toks[j + 1].rstrip("%"),
                    "fav_conf": toks[k - 1], "dog_conf": toks[k + 1], "spread": pts.replace(" pts", "")})
    return out


def fetch_yahoo(season, weeks, log):
    path = ROOT / "data" / f"yahoo_pickem_{season}.csv"
    rows = list(csv.DictReader(open(path))) if path.exists() else []
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for week in weeks:
        for name, typ in YAHOO_TYPES.items():
            try:
                got = parse_yahoo(http(YAHOO_URL.format(week=week, type=typ)))
            except Exception as exc:
                log(f"Yahoo week {week} {name}: {type(exc).__name__}")
                continue
            if not got:
                continue
            rows = [r for r in rows if not (r["week"] == str(week) and r["type"] == name)]
            rows += [{"week": week, "type": name, **g, "fetched_at": stamp} for g in got]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=YAHOO_FIELDS)
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (int(r["week"]), r["type"], r["fav"])))
    log(f"Yahoo pick distribution: {len(rows)} rows in {path.name}")


def snapshot_splits(season, kickoffs, log):
    """Keep the last pregame bets/money % per game and market from the newest Action Network scrape."""
    path = ROOT / "data" / f"public_splits_{season}.csv"
    keep = {(r["matchup_key"], r["market"]): r for r in csv.DictReader(open(path))} if path.exists() else {}
    files = sorted(glob.glob(str(ROOT / "data" / f"action_all_markets_{season}-*.csv")))
    if not files:
        return
    now = datetime.now(timezone.utc)
    added = 0
    for r in csv.DictReader(open(files[-1])):
        try:
            a, h = (canonical_team(x.strip()) for x in r["Matchup"].split("@"))
            bets = float(r["Bets %"].split("|")[0].strip().rstrip("%"))
            money = float(r["Money %"].split("|")[0].strip().rstrip("%"))
        except (ValueError, KeyError, AttributeError, IndexError):
            continue
        mk = f"{a}@{h}"
        info = kickoffs.get(mk)
        if not info or info[1] <= now:
            continue            # unknown game or already kicked off: keep the earlier pregame read
        keep[(mk, r["Market"])] = {"week": info[0], "matchup_key": mk, "market": r["Market"], "bets_first": bets,
                                   "money_first": money, "line": r.get("Line", ""),
                                   "captured_at": now.isoformat(timespec="seconds")}
        added += 1
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SPLIT_FIELDS)
        w.writeheader()
        w.writerows(sorted(keep.values(), key=lambda r: (int(r["week"]), r["matchup_key"], r["market"])))
    log(f"Public splits: {added} pregame rows refreshed, {len(keep)} kept")


# ── angles ───────────────────────────────────────────────────────────────────

def load_games(text, season):
    games = [r for r in csv.DictReader(io.StringIO(text)) if r["season"] == str(season) and r["game_type"] == "REG"]
    games.sort(key=lambda g: (int(g["week"]), g["gameday"], g["gametime"] or ""))
    return games


def kickoff(g):
    return datetime.fromisoformat(f"{g['gameday']}T{g['gametime'] or '13:00'}").replace(tzinfo=ET)


def team_form(games):
    """{game_id: {team: (win_pct, games, over_pct, total_games)}} entering each game."""
    rec = {}
    out = {}
    for g in games:
        h, a = tla(g["home_team"]), tla(g["away_team"])
        out[g["game_id"]] = {}
        for t in (h, a):
            w, n, o, on = rec.get(t, (0, 0, 0, 0))
            out[g["game_id"]][t] = (w / n if n else None, n, o / on if on else None, on)
        if not g["home_score"]:
            continue
        hs, as_ = int(g["home_score"]), int(g["away_score"])
        total = float(g["total_line"]) if g["total_line"] else None
        for t, won in ((h, hs > as_ if hs != as_ else 0.5), (a, as_ > hs if hs != as_ else 0.5)):
            w, n, o, on = rec.get(t, (0, 0, 0, 0))
            over = None if total is None or hs + as_ == total else (hs + as_ > total)
            rec[t] = (w + float(won), n + 1, o + (1 if over else 0), on + (0 if over is None else 1))
    return out


def ats(g, team, spread_home=None):
    """True/False/None (push or unplayed) for `team` covering. spread_home: home favored by (nflverse sign)."""
    if not g["home_score"]:
        return None
    sp = float(spread_home if spread_home is not None else g["spread_line"])
    hs, as_ = int(g["home_score"]), int(g["away_score"])
    margin = (hs - as_) if team == tla(g["home_team"]) else (as_ - hs)
    line = sp if team == tla(g["home_team"]) else -sp
    return None if margin == line else margin > line


def under(g):
    if not g["home_score"] or not g["total_line"]:
        return None
    t = int(g["home_score"]) + int(g["away_score"])
    return None if t == float(g["total_line"]) else t < float(g["total_line"])


def plays(games, form, yahoo, splits):
    """Every (angle, game, bet) the rules select, played or not."""
    last_week = max(int(g["week"]) for g in games)
    out = []
    for g in games:
        if not g["spread_line"]:
            continue
        wk, gid = int(g["week"]), g["game_id"]
        h, a = tla(g["home_team"]), tla(g["away_team"])
        mk = f"{a}@{h}"
        sp = float(g["spread_line"])
        fav, dog = (h, a) if sp > 0 else (a, h)
        f = form[gid]
        base = {"week": wk, "matchup_key": mk, "kickoff": kickoff(g).isoformat(), "game": g}

        def add(angle, bet, result, line):
            out.append({**base, "angle": angle, "bet": bet, "line": line, "result": result})

        for t, o in ((h, a), (a, h)):
            wp, n, _op, _on = f[t]
            owp, on_, _x, _y = f[o]
            if wk >= 13 and n >= 9 and on_ >= 9 and wp is not None and owp is not None and wp >= .60 and owp <= .30:
                line = sp if t == h else -sp
                add("contender_vs_bad", f"{t} {-line:+g}", ats(g, t), line)
            if wk == last_week and wp is not None and n >= 9 and wp >= .75 and t == fav and sp != 0:
                line = sp if t == h else -sp
                add("final_week_top", f"{t} {-line:+g}", ats(g, t), line)
        if wk >= 8 and g["total_line"]:
            hot = sum(1 for t in (h, a) if f[t][2] is not None and f[t][3] >= 5 and f[t][2] >= .65)
            if hot:
                add(f"hot_over_under_{min(hot, 2)}", f"Under {g['total_line']}", under(g), float(g["total_line"]))
        if g["total_line"] and sp != 0 and 16 <= float(g["total_line"]) / 2 - abs(sp) / 2 < 18:
            line = sp if dog == h else -sp
            add("dog_implied_16_18", f"{dog} {-line:+g}", ats(g, dog), line)
        if g["weekday"] == "Monday" and sp != 0:
            line = sp if dog == h else -sp
            add("mnf_dog", f"{dog} {-line:+g}", ats(g, dog), line)
            if g["total_line"]:
                add("mnf_under", f"Under {g['total_line']}", under(g), float(g["total_line"]))
        y = yahoo.get((wk, frozenset({h, a})))
        if y and y.get("spread"):
            yfav, ys = y["fav"], float(y["spread"])            # Yahoo's favorite gives ys points
            crowd_on_fav = float(y["fav_pct"]) >= 50
            side = y["dog"] if crowd_on_fav else yfav          # fade the crowd
            spread_home = ys if yfav == h else -ys             # home favored by (nflverse sign)
            add("yahoo_crowd_fade", f"{side} ({'+' if side != yfav else '-'}{ys:g} Yahoo)",
                ats(g, side, spread_home), ys)
        s = splits.get((mk, "Spread"))
        if s:
            share = max(s["bets_first"], 100 - s["bets_first"])
            if 70 <= share <= 75:
                public = a if s["bets_first"] >= 50 else h      # first listed side = away
                side = h if public == a else a
                line = sp if side == h else -sp
                add("public_70_75", f"{side} {-line:+g} (fade {share:.0f}% public)", ats(g, side), line)
    return out


def tally(rs):
    w = sum(1 for r in rs if r["result"] is True)
    l = sum(1 for r in rs if r["result"] is False)
    return {"w": w, "l": l, "pct": round(w / (w + l), 4) if w + l else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=None)
    ap.add_argument("--games")
    ap.add_argument("--fetch-yahoo", action="store_true")
    args = ap.parse_args()
    season = args.season
    if season is None:
        try:
            season = int(json.loads((ROOT / "data" / "current_week.json").read_text())["season"])
        except Exception:
            season = datetime.now().year
    text = Path(args.games).read_text() if args.games else http(GAMES_URL)
    games = load_games(text, season)
    if not games:
        print(f"No {season} schedule; nothing to track")
        return
    kickoffs = {f"{tla(g['away_team'])}@{tla(g['home_team'])}": (int(g["week"]), kickoff(g).astimezone(timezone.utc))
                for g in games}
    log = print
    open_weeks = sorted({int(g["week"]) for g in games if not g["home_score"]})
    if args.fetch_yahoo:
        played = sorted({int(g["week"]) for g in games if g["home_score"]})
        fetch_yahoo(season, sorted(set(played[-1:] + open_weeks[:1])), log)   # last graded + current week
    snapshot_splits(season, kickoffs, log)

    ypath = ROOT / "data" / f"yahoo_pickem_{season}.csv"
    yahoo = {(int(r["week"]), frozenset({r["fav"], r["dog"]})): r
             for r in (csv.DictReader(open(ypath)) if ypath.exists() else []) if r["type"] == "s"}
    spath = ROOT / "data" / f"public_splits_{season}.csv"
    splits = {(r["matchup_key"], r["market"]): {**r, "bets_first": float(r["bets_first"])}
              for r in (csv.DictReader(open(spath)) if spath.exists() else [])}

    allp = plays(games, team_form(games), yahoo, splits)
    now = datetime.now(timezone.utc)
    summary = {"season": season, "generated_at": now.isoformat(timespec="seconds"),
               "live_since": LIVE_SINCE.isoformat(), "rules": ANGLES,
               "note": "Pre-registered Dec 3 2026. 'live' counts only games after live_since; 'in_sample' is "
                       "earlier 2026 games. Break-even 52.4% at -110.", "angles": {}, "upcoming": []}
    for angle in ANGLES:
        rs = [p for p in allp if p["angle"] == angle and p["result"] is not None]
        since = LIVE_SINCE_BY_ANGLE.get(angle, LIVE_SINCE)
        live = [p for p in rs if datetime.fromisoformat(p["kickoff"]) >= since]
        summary["angles"][angle] = {"live": tally(live), "in_sample_2026": tally([p for p in rs if p not in live]),
                                    "by_week": {str(w): tally([p for p in rs if p["week"] == w])
                                                for w in sorted({p["week"] for p in rs})}}
    current = open_weeks[0] if open_weeks else None      # records for later weeks aren't final yet
    for p in allp:
        if p["result"] is None and p["week"] == current and datetime.fromisoformat(p["kickoff"]) > now:
            summary["upcoming"].append({k: p[k] for k in ("week", "matchup_key", "kickoff", "angle", "bet", "line")})
    out = ROOT / "data" / "backtests" / f"angle_tracker_{season}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"Angle tracker {season}:")
    for angle, v in summary["angles"].items():
        print(f"  {angle:20s} live {v['live']['w']}-{v['live']['l']}   in-sample {v['in_sample_2026']['w']}-{v['in_sample_2026']['l']}")
    for u in summary["upcoming"]:
        print(f"  UPCOMING wk{u['week']} {u['matchup_key']:8s} {u['angle']:18s} {u['bet']}")


if __name__ == "__main__":
    main()
