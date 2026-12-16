#!/usr/bin/env python3
"""One-off probe: sign in to KillerSports and describe the contest pages.

Runs in GitHub Actions (Workflow 16) with KILLERSPORTS_USER / KILLERSPORTS_PASS. Logs only
page structure (URLs, forms and their field names, table headers and the first rows, links),
never the credentials. Full HTML + screenshots go to an Actions artifact for inspection.
"""

import json
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "https://killersports.com"
PAGES = {"picks": f"{BASE}/contest-nfl/picks", "leaderboard": f"{BASE}/contest-nfl/leaderboard"}
OUT = Path("ks_probe")


def describe(page, name):
    OUT.mkdir(exist_ok=True)
    html = page.content()
    secret_user = os.environ.get("KILLERSPORTS_USER", "")
    if secret_user:
        html = html.replace(secret_user, "<USER>")
    (OUT / f"{name}.html").write_text(html)
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
    info = page.evaluate("""() => {
      const t = s => (s || '').replace(/\\s+/g, ' ').trim().slice(0, 120);
      const forms = [...document.forms].map(f => ({action: f.action, method: f.method, id: f.id,
        fields: [...f.elements].slice(0, 80).map(e => ({tag: e.tagName, type: e.type, name: e.name, id: e.id,
          value: e.type === 'password' ? '' : t(e.value), label: t(e.labels && e.labels[0] && e.labels[0].innerText)}))}));
      const tables = [...document.querySelectorAll('table')].slice(0, 6).map(tb => ({
        cls: tb.className, rows: [...tb.rows].slice(0, 8).map(r => [...r.cells].map(c => t(c.innerText)))}));
      const inputsOutsideForms = [...document.querySelectorAll('input,select,button')].filter(e => !e.form).slice(0, 60)
        .map(e => ({tag: e.tagName, type: e.type, name: e.name, id: e.id, cls: t(e.className), text: t(e.innerText || e.value)}));
      const links = [...document.links].map(a => a.href).filter(h => h.includes('contest')).slice(0, 40);
      return {title: document.title, forms, tables, inputsOutsideForms, links,
              text: t(document.body.innerText).slice(0, 120), bodyText: (document.body.innerText || '').slice(0, 3000)};
    }""")
    if secret_user:
        info = json.loads(json.dumps(info).replace(secret_user, "<USER>"))
    print(f"\n===== {name}: {page.url}")
    print(json.dumps({k: v for k, v in info.items() if k != "bodyText"}, indent=1)[:12000])
    print(f"----- {name} visible text (first 3000 chars) -----")
    print(info["bodyText"])


def main():
    user, pw = os.environ.get("KILLERSPORTS_USER"), os.environ.get("KILLERSPORTS_PASS")
    if not user or not pw:
        print("KILLERSPORTS_USER / KILLERSPORTS_PASS not set")
        sys.exit(1)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 1600})
        page.goto(PAGES["picks"], wait_until="networkidle")
        describe(page, "before_login")
        pw_box = page.locator("input[type=password]")
        if pw_box.count() == 0:
            for sel in ["a:has-text('Log In')", "a:has-text('Login')", "a:has-text('Sign In')", "text=Log in"]:
                if page.locator(sel).count():
                    page.locator(sel).first.click()
                    page.wait_for_load_state("networkidle")
                    break
            describe(page, "login_page")
        pw_box = page.locator("input[type=password]")
        if pw_box.count() == 0:
            print("No password field found; stopping")
            sys.exit(1)
        form = pw_box.first.locator("xpath=ancestor::form[1]")
        scope = form if form.count() else page
        userbox = scope.locator("input[type=email], input[name*=user i], input[name*=email i], input[type=text]").first
        userbox.fill(user)
        pw_box.first.fill(pw)
        submit = scope.locator("button[type=submit], input[type=submit], button:has-text('Log'), button:has-text('Sign')").first
        if submit.count():
            submit.click()
        else:
            pw_box.first.press("Enter")
        page.wait_for_load_state("networkidle")
        print(f"\nAfter login submit: {page.url}  (password field still present: {page.locator('input[type=password]').count() > 0})")
        for name, url in PAGES.items():
            page.goto(url, wait_until="networkidle")
            describe(page, name)
        browser.close()


if __name__ == "__main__":
    main()
