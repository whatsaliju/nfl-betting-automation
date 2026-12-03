#!/usr/bin/env python3
"""Temporary: find how Yahoo's pick-distribution page switches between its four views."""
import re, urllib.request
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
html = urllib.request.urlopen(urllib.request.Request("https://football.fantasysports.yahoo.com/pickem/pickdistribution?week=12", headers=UA), timeout=30).read().decode("utf-8", "replace")
for label in ("No Spread or Confidence", "Spread Only", "Confidence Only", "Spread and Confidence"):
    i = html.find(label)
    print(f"\n=== {label} at {i}:", re.sub(r"\s+", " ", html[max(0, i - 700): i + 120]))
