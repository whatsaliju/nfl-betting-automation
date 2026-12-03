#!/usr/bin/env python3
"""Temporary probe: what Yahoo's public pick'em pick-distribution page returns (no login)."""
import re, urllib.request
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
for url in ("https://football.fantasysports.yahoo.com/pickem/pickdistribution",
            "https://football.fantasysports.yahoo.com/pickem/pickdistribution?week=12",
            "https://football.fantasysports.yahoo.com/pickem/pickdistribution?week=12&type=s"):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            html = r.read().decode("utf-8", "replace")
            print(f"\n===== {url} -> {r.status} {r.geturl()} {len(html)} bytes")
    except Exception as e:
        print(f"\n===== {url} -> {type(e).__name__} {e}")
        continue
    i = html.find("%")
    for m in list(re.finditer(r"\d{1,3}%", html))[:6]:
        s = max(0, m.start() - 300)
        print("--- context:", re.sub(r"\s+", " ", html[s:m.end() + 200]))
    print("--- title:", re.search(r"<title>(.*?)</title>", html, re.S).group(1) if "<title>" in html else None)
    print("--- tables:", html.count("<table"), "week links:", sorted(set(re.findall(r"week=(\d+)", html)))[:25])
