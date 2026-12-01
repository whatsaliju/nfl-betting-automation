#!/usr/bin/env python3
"""Print what Action Network's no-login feeds carry for the next NFL games (lines, books, splits).

Used to decide whether the public feed can replace the cookie-login scrape. No secrets.
"""
import json
import sys
import urllib.parse
import urllib.request
from datetime import date, timedelta

sys.path.insert(0, "scrapers")
from action_network_public_feed import HEADERS, game_rows  # noqa: E402

BASES = {
    "v2": "https://api.actionnetwork.com/web/v2/scoreboard/nfl",
    "v1": "https://api.actionnetwork.com/web/v1/scoreboard/nfl",
}


def get(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def walk_keys(obj, prefix="", out=None, depth=0):
    out = out if out is not None else set()
    if depth > 6:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}.{k}" if not k.isdigit() else f"{prefix}.<id>"
            out.add(key)
            walk_keys(v, key, out, depth + 1)
    elif isinstance(obj, list) and obj:
        walk_keys(obj[0], prefix + "[]", out, depth + 1)
    return out


today = date.today()
days = [(today + timedelta(d)).strftime("%Y%m%d") for d in range(0, 8)]
for name, base in BASES.items():
    for extra in ({"periods": "event"}, {}):
        for d in days:
            q = urllib.parse.urlencode({"bookIds": "15,30,68,69,71,75,79,123", "date": d, **extra})
            try:
                data = get(f"{base}?{q}")
            except Exception as exc:
                print(f"{name} {extra} {d}: {type(exc).__name__} {exc}")
                continue
            games = data.get("games") or []
            if not games:
                continue
            g = games[0]
            print(f"\n===== {name} {extra} {d}: {len(games)} games")
            keys = sorted(k for k in walk_keys(g) if any(s in k.lower() for s in
                          ("bet_info", "percent", "public", "money", "ticket", "num_bets", "markets", "odds")))
            print("keys:", json.dumps(keys[:120]))
            if name == "v2":
                for r in game_rows(g, "probe"):
                    print("row:", r)
            mk = g.get("markets") or {}
            sample = next(iter(mk.values()), None) if isinstance(mk, dict) else None
            print("one book:", json.dumps(sample)[:1500] if sample else None)
            if g.get("odds"):
                print("odds[0]:", json.dumps(g["odds"][0])[:1500])
            break
