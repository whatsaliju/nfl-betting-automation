#!/usr/bin/env python3
"""Temporary: pull Yahoo pick'em pick distribution (straight-up and spread views), Weeks 1-13, as CSV."""
import html as H, re, sys, urllib.request
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
BASE = "https://football.fantasysports.yahoo.com"
def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read().decode("utf-8", "replace")
first = get(BASE + "/pickem/pickdistribution?week=12")
links = {H.unescape(t).strip(): H.unescape(h) for h, t in re.findall(r'<a[^>]+href="([^"]*pickdistribution[^"]*)"[^>]*>([^<]+)</a>', first)}
print("# mode links:", {k: v for k, v in links.items() if not k.isdigit()}, file=sys.stderr)
modes = {"su": None, "spread": links.get("Spread Only")}
def parse(page):
    body = page[page.find("<body"):]
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", body, flags=re.S)
    toks = [H.unescape(x).strip() for x in re.split(r"<[^>]+>", text)]
    toks = [x for x in toks if x]
    out = []
    for i, x in enumerate(toks):
        if x == "Favorite Pick Percentage":
            fav = toks[i - 1]; fp = toks[i + 1]
            j = toks.index("Underdog Pick Percentage", i)
            dog = toks[j - 1]; dp = toks[j + 1]
            # the per-game table: abbreviations then '... pts' under the favorite column
            k = toks.index("Record", j)
            abbr1, abbr2 = toks[j + 2], toks[j + 3]
            pts = next((toks[m] for m in range(k, k + 6) if toks[m].endswith("pts")), "")
            home_fav = toks[i - 2] == "@"   # '@' sits before the home team's name
            out.append([fav, fp.rstrip("%"), dog, dp.rstrip("%"), abbr1, abbr2, pts.replace(" pts", ""), "1" if home_fav else "0"])
    return out
w = csv_out = None
print("mode,week,favorite,fav_pct,underdog,dog_pct,abbr_first,abbr_second,spread,fav_is_home")
for mode, href in modes.items():
    for week in range(1, 14):
        url = BASE + "/pickem/pickdistribution?week=%d" % week
        if href:
            q = re.sub(r"week=\d+", "", href.split("?", 1)[1]).strip("&")
            url = BASE + "/pickem/pickdistribution?" + (q + "&" if q else "") + "week=%d" % week
        try:
            rows = parse(get(url))
        except Exception as e:
            print(f"# {mode} week {week}: {type(e).__name__} {e}", file=sys.stderr); continue
        for r in rows:
            print(",".join([mode, str(week)] + [c.replace(",", " ") for c in r]))
