#!/usr/bin/env python3
"""KillerSports NFL contest: read the posted lines and the standings (Workflow 16).

Signs in with KILLERSPORTS_USER / KILLERSPORTS_PASS (GitHub secrets; never printed) and:

  1. reads My Picks for the week (picks?round=week_N): each game's "Spread: HOME ±x" and
     "Total: t" -> data/contest/contest_lines_{season}_wk{week}.csv (matchup_key, home_spread,
     total, note), the file build_top_picks.py already prefers over any snapshot;
  2. reads the Standings table -> data/contest/killersports_standings_{season}.json
     (rank, entrant, points, record, picks used; our own row flagged);
  3. logs the markup of the first open (pickable) game so the pick submitter can be built
     against the real buttons.

Writes nothing for the lines when the week isn't open yet (no spreads on the page) and
exits 0, so an early run is harmless.

Usage: killersports_contest.py [--week N] [--season S]
"""

import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analyzers"))
sys.path.insert(0, str(ROOT / "scripts"))
from nfl_common import canonical_team  # noqa: E402

BASE = "https://killersports.com/contest-nfl"

GAME_RE = re.compile(
    r"\n([A-Z]{2,3})\n@\n([A-Z]{2,3})\n(?:Final:[^\n]*\n)?Spread: ([A-Z]{2,3}) ([+-]?\d+(?:\.\d+)?|PK)\nTotal: (\d+(?:\.\d+)?)")


def tla(t):
    return canonical_team(t) or t


def parse_games(text):
    """[(away, home, home_spread, total)] from the picks page text."""
    out, seen = [], set()
    for away, home, team, val, total in GAME_RE.findall("\n" + text):
        away, home, team = tla(away), tla(home), tla(team)
        v = 0.0 if val == "PK" else float(val)
        home_spread = v if team == home else -v
        if (away, home) in seen:
            continue
        seen.add((away, home))
        out.append((away, home, home_spread, float(total)))
    return out


def parse_standings(page, me):
    rows = page.evaluate("""() => {
      const tb = document.querySelector('table'); if (!tb) return [];
      return [...tb.rows].slice(1).map(r => [...r.cells].map(c => c.innerText.trim()));
    }""")
    out = []
    for r in rows:
        if len(r) < 7 or not r[0].isdigit():
            continue
        w, l, p = (int(x) for x in r[3].split("-"))
        out.append({"rank": int(r[0]), "entrant": "(you)" if r[1] == me else r[1], "points": float(r[2]), "w": w, "l": l, "p": p,
                    "picks_used": int(r[6]), "picks_left": 100 - int(r[6]), "me": r[1] == me})
    return out


def login(page, user, pw):
    page.goto(f"{BASE}/login", wait_until="networkidle")
    page.fill("#username", user)
    page.fill("#password", pw)
    page.click("form button[type=submit]")
    page.wait_for_load_state("networkidle")
    if page.locator("input[type=password]").count():
        raise SystemExit("KillerSports login failed (still on the sign-in form)")


def log_open_game_markup(page):
    """Print the first open game card (the element after the first date divider) and every
    button/input inside it, so the pick submitter can target the real controls."""
    info = page.evaluate("""() => {
      const div = document.querySelector('h3.date-divider');
      let card = div ? div.nextElementSibling : null;
      while (card && card.tagName === 'H3') card = card.nextElementSibling;
      if (!card) return null;
      const ctls = [...card.querySelectorAll('button, input, select, a, form')].map(e => ({
        tag: e.tagName, type: e.type || '', name: e.name || '', value: e.value || '', id: e.id || '',
        cls: e.className || '', text: (e.innerText || '').trim().slice(0, 40), action: e.action || '',
        method: e.method || '', data: Object.assign({}, e.dataset)}));
      return {html: card.outerHTML.slice(0, 5000), controls: ctls};
    }""")
    print("\n----- first pickable game markup -----")
    print(json.dumps(info, indent=1)[:9000] if info else "(no open game card on the page)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--week")
    ap.add_argument("--season")
    args = ap.parse_args()
    from resolve_week import resolve
    r = resolve(args.week or None, args.season or None)
    season, week = r["season"], r["week"]
    user, pw = os.environ.get("KILLERSPORTS_USER"), os.environ.get("KILLERSPORTS_PASS")
    if not user or not pw:
        raise SystemExit("KILLERSPORTS_USER / KILLERSPORTS_PASS not set")
    out_dir = ROOT / "data" / "contest"
    out_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome")   # the runner's Chrome (Wf 3 installs it)
        except Exception:
            browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 1600})
        login(page, user, pw)

        page.goto(f"{BASE}/picks?round=week_{week}", wait_until="networkidle")
        text = page.inner_text("body")
        used = re.search(r"(\d+)/100\s*\nPICKS USED", text)
        games = parse_games(text)
        print(f"Season {season} Week {week}: {len(games)} games with contest lines"
              + (f"; picks used {used.group(1)}/100" if used else ""))
        if games:
            path = out_dir / f"contest_lines_{season}_wk{week}.csv"
            with open(path, "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["matchup_key", "home_spread", "total", "note"])
                for away, home, hs, total in games:
                    fav = home if hs < 0 else away
                    w.writerow([f"{away}@{home}", f"{hs:g}", f"{total:g}",
                                f"KillerSports: {fav} -{abs(hs):g}" if hs else "KillerSports: PK"])
            print(f"Wrote {path.relative_to(ROOT)}")
            for g in games:
                print(f"  {g[0]}@{g[1]}  home {g[2]:+g}  total {g[3]:g}")
            log_open_game_markup(page)
        else:
            print("Week not open yet (no spreads on the page); contest lines unchanged")

        page.goto(f"{BASE}/leaderboard", wait_until="networkidle")
        standings = parse_standings(page, user)
        if standings:
            mine = next((s for s in standings if s["me"]), None)
            doc = {"season": int(season), "week": week, "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "picks_used": int(used.group(1)) if used else (mine or {}).get("picks_used"),
                   "me": mine, "standings": standings[:40]}
            (out_dir / f"killersports_standings_{season}.json").write_text(json.dumps(doc, indent=1))
            print(f"Standings: {len(standings)} entrants; ours: "
                  + (f"#{mine['rank']} {mine['points']} pts, {mine['picks_left']} picks left" if mine else "not found"))
        browser.close()


if __name__ == "__main__":
    main()
