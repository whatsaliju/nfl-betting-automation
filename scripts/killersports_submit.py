#!/usr/bin/env python3
"""Enter KillerSports contest picks that Liju confirmed (Workflow 16, `picks` input).

  --picks "SF@LAC:ou:over,CHI@BUF:ou:over,BAL@PIT:ats:home"
      matchup AWAY@HOME (our TLAs), pick type ats|ou, value away|home (ats) or over|under (ou)

For each pick: open My Picks for the week, find the game card by its matchup, click the
button of the matching form (POST /contest-nfl/picks/submit with game_id / pick_type /
pick_value). Skips a pick already selected (clicking again could clear it), a locked game,
or one that isn't on the page. Then re-reads the page and prints, per pick, whether the
button now shows as selected, plus picks used before/after. Exit 1 if any pick wasn't
confirmed. Credentials come from KILLERSPORTS_USER / KILLERSPORTS_PASS and are never printed.
"""

import argparse
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "analyzers"))
from killersports_contest import BASE, login, tla  # noqa: E402

VALID = {"ats": {"away", "home"}, "ou": {"over", "under"}}

CARD_STATE_JS = """(args) => {
  const [away, home, type, value] = args;
  const norm = t => ({WSH:'WAS', LA:'LAR', JAC:'JAX'}[t] || t);
  for (const card of document.querySelectorAll('.game-card')) {
    const teams = [...card.querySelectorAll('.game-matchup span:not(.vs)')].map(s => norm(s.innerText.trim()));
    if (teams[0] !== away || teams[1] !== home) continue;
    const forms = [...card.querySelectorAll('form')];
    const f = forms.find(f => f.querySelector('input[name=pick_type]')?.value === type &&
                              f.querySelector('input[name=pick_value]')?.value === value);
    const btn = f ? f.querySelector('button') : null;
    return {found: true, open: !!btn && !btn.disabled, locked: /LOCKED/i.test(card.innerText),
            cls: btn ? btn.className : '', label: btn ? btn.innerText.trim() : '',
            selected: !!btn && /selected|active|picked|chosen|current/i.test(btn.className),
            others: forms.filter(x => x !== f).map(x => x.querySelector('button')?.className || '')};
  }
  return {found: false};
}"""


def parse_picks(s):
    out = []
    for item in [x.strip() for x in s.split(",") if x.strip()]:
        parts = item.split(":")
        m = re.fullmatch(r"([A-Za-z]{2,3})@([A-Za-z]{2,3})", parts[0]) if len(parts) == 3 else None
        typ, val = (parts[1].lower(), parts[2].lower()) if len(parts) == 3 else ("", "")
        if not m or typ not in VALID or val not in VALID[typ]:
            raise SystemExit(f"Bad pick '{item}' (want AWAY@HOME:ats:away|home or AWAY@HOME:ou:over|under)")
        out.append((tla(m.group(1).upper()), tla(m.group(2).upper()), typ, val))
    return out


SECTION_JS = """(args) => {
  const [away, home, type] = args;
  const norm = t => ({WSH:'WAS', LA:'LAR', JAC:'JAX'}[t] || t);
  for (const card of document.querySelectorAll('.game-card')) {
    const teams = [...card.querySelectorAll('.game-matchup span:not(.vs)')].map(s => norm(s.innerText.trim()));
    if (teams[0] !== away || teams[1] !== home) continue;
    const sec = [...card.querySelectorAll('.game-pick-section')].find(x =>
      x.querySelector(`input[name=pick_type][value=${type}]`));
    if (!sec) return {found: true, section: false};
    const del = sec.querySelector('.pick-btn-delete');
    const sel = sec.querySelector('.pick-btn.selected:not(.pick-btn-delete)');
    return {found: true, section: true, hasDelete: !!del, selected: sel ? sel.innerText.trim() : ''};
  }
  return {found: false};
}"""


def parse_removals(s):
    out = []
    for item in [x.strip() for x in (s or "").split(",") if x.strip()]:
        parts = item.split(":")
        m = re.fullmatch(r"([A-Za-z]{2,3})@([A-Za-z]{2,3})", parts[0]) if len(parts) == 2 else None
        if not m or parts[1].lower() not in VALID:
            raise SystemExit(f"Bad removal '{item}' (want AWAY@HOME:ats or AWAY@HOME:ou)")
        out.append((tla(m.group(1).upper()), tla(m.group(2).upper()), parts[1].lower()))
    return out


def picks_used(page):
    m = re.search(r"(\d+)/100", page.inner_text(".stats-row") if page.locator(".stats-row").count() else "")
    return int(m.group(1)) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--picks", default="")
    ap.add_argument("--remove", default="", help="AWAY@HOME:ats|ou, comma-separated: clear that existing pick")
    ap.add_argument("--week", required=True)
    args = ap.parse_args()
    picks = parse_picks(args.picks) if args.picks.strip() else []
    removals = parse_removals(args.remove)
    user, pw = os.environ.get("KILLERSPORTS_USER"), os.environ.get("KILLERSPORTS_PASS")
    if not user or not pw:
        raise SystemExit("KILLERSPORTS_USER / KILLERSPORTS_PASS not set")
    url = f"{BASE}/picks?round=week_{args.week}"
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome")
        except Exception:
            browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 1600})
        login(page, user, pw)
        page.goto(url, wait_until="networkidle")
        before = picks_used(page)
        print(f"Week {args.week}: picks used before {before}/100; entering {len(picks)}")
        clicked = removed = 0
        for away, home, typ in removals:
            st = page.evaluate(SECTION_JS, [away, home, typ])
            tag = f"{away}@{home} {typ}"
            if not st.get("found") or not st.get("section"):
                print(f"  SKIP remove {tag}: game/section not on the page")
                continue
            if not st.get("hasDelete"):
                print(f"  SKIP remove {tag}: no pick to remove (or locked)")
                continue
            card = page.locator(".game-card").filter(has=page.locator(".game-matchup", has_text=away)) \
                .filter(has=page.locator(".game-matchup", has_text=home)).first
            card.locator(f".game-pick-section:has(input[name=pick_type][value={typ}]) .pick-btn-delete").first.click()
            page.wait_for_load_state("networkidle")
            if f"round=week_{args.week}" not in page.url:
                page.goto(url, wait_until="networkidle")
            removed += 1
            print(f"  removed {tag} (was {st.get('selected')})")
        for away, home, typ, val in picks:
            st = page.evaluate(CARD_STATE_JS, [away, home, typ, val])
            tag = f"{away}@{home} {typ}:{val}"
            if not st["found"]:
                print(f"  SKIP {tag}: game not on the page")
                continue
            if st["selected"]:
                print(f"  SKIP {tag}: already picked ({st['label']})")
                continue
            if not st["open"]:
                print(f"  SKIP {tag}: locked or no button")
                continue
            page.locator(".game-card").filter(has=page.locator(".game-matchup", has_text=away)) \
                .filter(has=page.locator(".game-matchup", has_text=home)).first \
                .locator(f"form:has(input[name=pick_type][value={typ}]):has(input[name=pick_value][value={val}]) button") \
                .first.click()
            page.wait_for_load_state("networkidle")
            if f"round=week_{args.week}" not in page.url:
                page.goto(url, wait_until="networkidle")
            clicked += 1
            print(f"  clicked {tag} ({st['label']})")

        page.goto(url, wait_until="networkidle")
        after = picks_used(page)
        print(f"\nPicks used after {after}/100 (before {before})")
        # The page's "selected" styling isn't known yet: confirm by the class when it shows one,
        # else by the season pick counter going up by exactly the number of clicks.
        counted = before is not None and after is not None and after - before == clicked - removed
        for away, home, typ in removals:
            st = page.evaluate(SECTION_JS, [away, home, typ])
            gone = st.get("found") and not st.get("selected")
            counted = counted and bool(gone)
            print(f"  {'OK  ' if gone else 'FAIL'} removed {away}@{home} {typ}  (now selected: {st.get('selected') or 'none'})")
        ok = counted
        for away, home, typ, val in picks:
            st = page.evaluate(CARD_STATE_JS, [away, home, typ, val])
            mark = "OK  " if st.get("selected") else ("ok? " if counted else "FAIL")
            print(f"  {mark} {away}@{home} {typ}:{val}  {st.get('label', '')}  btn[{st.get('cls', '')}] other[{', '.join(st.get('others', []))}]")
        print(f"Counter check: +{clicked} -{removed}, picks used {before} -> {after}: {'matches' if counted else 'MISMATCH'}")
        browser.close()
    if not ok:
        print("Some picks are not confirmed as selected — check My Picks on the site.")
        sys.exit(1)


if __name__ == "__main__":
    main()
