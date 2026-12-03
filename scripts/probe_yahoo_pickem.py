#!/usr/bin/env python3
"""Temporary probe: structure of Yahoo's public pick'em pick-distribution page."""
import re, urllib.request
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
url = "https://football.fantasysports.yahoo.com/pickem/pickdistribution?week=12"
html = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read().decode("utf-8", "replace")
body = html[html.find("<body"):]
tables = re.findall(r"<table.*?</table>", body, re.S)
print("tables in body:", len(tables))
for t in tables[:3]:
    print("\n=== TABLE raw (first 2500 chars) ===")
    print(re.sub(r"\s+", " ", t)[:2500])
text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", body, flags=re.S)
text = re.sub(r"<[^>]+>", " | ", text)
text = re.sub(r"(\s*\|\s*)+", " | ", text)
i = text.find("%")
print("\n=== TEXT around first % ===")
print(text[max(0, i - 1500): i + 3000])
