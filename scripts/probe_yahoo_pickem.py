#!/usr/bin/env python3
"""Temporary: Yahoo pick distribution for all four views (type '', s, c, sc), Weeks 1-13, as CSV."""
import html as H, re, sys, urllib.request
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
BASE = "https://football.fantasysports.yahoo.com/pickem/pickdistribution?gid=&week=%d&type=%s"
def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read().decode("utf-8", "replace")
def parse(page):
    body = page[page.find("<body"):]
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", body, flags=re.S)
    toks = [H.unescape(x).strip() for x in re.split(r"<[^>]+>", text)]
    toks = [x for x in toks if x]
    out = []
    for i, x in enumerate(toks):
        if x != "Favorite Pick Percentage":
            continue
        fp = toks[i + 1]
        j = toks.index("Underdog Pick Percentage", i)
        dp = toks[j + 1]
        a1, a2 = toks[j + 2], toks[j + 3]
        k = toks.index("Avg. Confidence", j)
        c1, c2 = toks[k - 1], toks[k + 1]
        r = toks.index("Record", k)
        pts = next((toks[m] for m in range(r, r + 6) if toks[m].endswith("pts")), "")
        out.append([a1, fp.rstrip("%"), a2, dp.rstrip("%"), c1, c2, pts.replace(" pts", "")])
    return out
print("type,week,fav,fav_pct,dog,dog_pct,fav_conf,dog_conf,spread")
for typ in ("", "s", "c", "sc"):
    for week in range(1, 14):
        try:
            for row in parse(get(BASE % (week, typ))):
                print(",".join([typ or "su", str(week)] + row))
        except Exception as e:
            print(f"# {typ} {week}: {type(e).__name__} {e}", file=sys.stderr)
