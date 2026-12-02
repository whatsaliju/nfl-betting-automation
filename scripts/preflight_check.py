#!/usr/bin/env python3
"""Check every outside dependency before game days, without running the pipeline.

Runs Monday night and Wednesday morning (Workflow 15) so a broken password, an expired
key or a changed feed shows up a day before the runs that need it:

  Action Network feed   the week's games come back complete (lines + bets/money %); when
                        every game of the week is final, the next week is checked instead
  nflverse schedule     reachable, has this season
  Football Zebras       site answers (referee assignments, Wf 1)
  RotoWire lineups      page answers (Wf 3)
  Odds API              key accepted and credits left, via the free /sports endpoint
                        (0 credits); fails under 100
  Gmail                 signs in to smtp.gmail.com with the app password, sends nothing

Any failure -> one email naming each problem, to the same Gmail account the pipeline
sends from (if Gmail itself is the problem the email can't go out, so the workflow also
fails and GitHub notifies the repo owner). Exit 1 on any failure. No credential is printed.
"""

import os
import smtplib
import sys
import urllib.parse
import urllib.request
from email.mime.text import MIMEText
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scrapers"))
sys.path.insert(0, str(ROOT / "scripts"))

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.headers, resp.read()


def check_feed(season, week):
    from action_network_public_feed import fetch_rows
    quiet = lambda *_a, **_k: None  # noqa: E731
    rows, problems, unplayed = fetch_rows(season, week, log=quiet)
    if not unplayed:
        if not str(week).isdigit() or int(week) >= 18:
            return True, f"Week {week} is final; no later regular-season week to check"
        week = int(week) + 1
        rows, problems, unplayed = fetch_rows(season, week, log=quiet)
    if problems:
        return False, f"Week {week}: {len(problems)} gaps, e.g. " + "; ".join(problems[:4])
    return True, f"Week {week}: {len(rows)} rows, every unplayed game has lines and splits"


def check_nflverse(season, games_text):
    if not games_text:
        return False, "schedule download failed"
    n = sum(1 for line in games_text.splitlines() if line.startswith(f"{season}_"))
    return n > 0, f"{n} games for {season}"


def check_site(url):
    status, _h, _b = http_get(url)
    return status == 200, f"HTTP {status}"


def check_odds_api():
    key = os.environ.get("ODDS_API_KEY")
    if not key:
        return False, "ODDS_API_KEY not set"
    status, headers, _b = http_get("https://api.the-odds-api.com/v4/sports/?" + urllib.parse.urlencode({"apiKey": key}))
    left = headers.get("x-requests-remaining")
    if status != 200:
        return False, f"HTTP {status}"
    if left is not None and float(left) < 100:
        return False, f"only {left} credits left"
    return True, f"key accepted, {left} credits left"


def check_gmail():
    user, pw = os.environ.get("GMAIL_USER"), os.environ.get("GMAIL_APP_PASSWORD")
    if not user or not pw:
        return False, "GMAIL_USERNAME / GMAIL_APP_PASSWORD secrets not set"
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as s:
            s.starttls()
            s.login(user, pw)
    except smtplib.SMTPAuthenticationError:
        return False, ("login rejected: the app password no longer works (a Google password change "
                       "revokes it). Make a new one and update GMAIL_APP_PASSWORD")
    return True, "signed in"


def send(lines):
    user, pw = os.environ.get("GMAIL_USER"), os.environ.get("GMAIL_APP_PASSWORD")
    if not user or not pw:
        return False
    msg = MIMEText("Pre-game-day check found problems:\n\n" + "\n".join(f"- {l}" for l in lines) +
                   "\n\nRepo actions: https://github.com/whatsaliju/nfl-betting-automation/actions\n")
    msg["Subject"] = f"NFL pipeline preflight: {len(lines)} problem{'s' if len(lines) != 1 else ''}"
    msg["From"] = msg["To"] = user
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as s:
            s.starttls()
            s.login(user, pw)
            s.send_message(msg)
        return True
    except smtplib.SMTPException:
        return False


def main():
    from resolve_week import GAMES_URL, resolve
    try:
        games_text = http_get(GAMES_URL, timeout=60)[2].decode()
    except Exception:
        games_text = None
    r = resolve(games_text=games_text)
    season, week = r["season"], r["week"]
    print(f"Season {season}, week {week} ({r['source']})")

    checks = [
        ("Action Network feed", lambda: check_feed(season, week)),
        ("nflverse schedule", lambda: check_nflverse(season, games_text)),
        ("Football Zebras", lambda: check_site("https://www.footballzebras.com/")),
        ("RotoWire lineups", lambda: check_site("https://www.rotowire.com/football/lineups.php")),
        ("Odds API", check_odds_api),
        ("Gmail", check_gmail),
    ]
    problems = []
    for name, fn in checks:
        try:
            ok, detail = fn()
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {str(exc)[:160]}"
        print(f"{'OK  ' if ok else 'FAIL'} {name}: {detail}")
        if not ok:
            problems.append(f"{name}: {detail}")
    if problems:
        if os.environ.get("PREFLIGHT_NO_EMAIL"):
            print("(PREFLIGHT_NO_EMAIL set: not emailed)")
        else:
            print("emailed" if send(problems) else "could not email the problems (see the Gmail line)")
        sys.exit(1)
    print("All dependencies OK")


if __name__ == "__main__":
    main()
