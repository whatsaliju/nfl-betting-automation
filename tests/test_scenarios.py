"""Replays situations that broke the pipeline in 2026, so a change that would break them
again fails in the PR instead of on game day.

Run: python3 -m pytest tests/ -q   (no network; every outside source is a fixture)
"""

import csv
import io
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for sub in ("scripts", "analyzers", "builders", "scrapers"):
    sys.path.insert(0, str(ROOT / sub))

import action_network_public_feed as feed  # noqa: E402
import build_top_picks  # noqa: E402
import build_week_master_table as master  # noqa: E402
import resolve_week as rw  # noqa: E402

SEASON = 2026


# ── fixtures ────────────────────────────────────────────────────────────────

def schedule_csv(games):
    """games: [(week, game_type, gameday, away, home, final)] -> nflverse games.csv text."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["game_id", "season", "game_type", "week", "gameday", "away_team", "home_team",
                "away_score", "home_score"])
    for wk, gt, day, away, home, final in games:
        w.writerow([f"{SEASON}_{wk:02d}_{away}_{home}", SEASON, gt, wk, day, away, home,
                    "20" if final else "", "17" if final else ""])
    return out.getvalue()


WEEK12_13 = schedule_csv([
    (1, "REG", "2026-09-10", "DAL", "PHI", True),
    (12, "REG", "2026-11-25", "GB", "LA", True),
    (12, "REG", "2026-11-26", "KC", "BUF", True),
    (12, "REG", "2026-11-30", "CAR", "TB", True),
    (13, "REG", "2026-12-03", "KC", "LA", False),
    (13, "REG", "2026-12-06", "JAX", "CHI", False),
])


def pointer(tmp_path, season, week):
    p = tmp_path / "current_week.json"
    p.write_text(json.dumps({"season": season, "week": str(week)}))
    return p


def utc(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


# ── week resolution ─────────────────────────────────────────────────────────

def test_late_wednesday_cron_keeps_the_pointer_week(tmp_path):
    # Nov 25 2026: GitHub ran Wednesday's 3pm cron at 00:30 UTC Thursday. The old date
    # formula read Thursday and started a "Week 13" pipeline in the middle of Week 12.
    r = rw.resolve(pointer_path=pointer(tmp_path, SEASON, 12), now=utc("2026-11-26T00:30:00"))
    assert (r["week"], r["source"]) == ("12", "current_week.json")


def test_calendar_fallback_uses_eastern_time(tmp_path):
    # No pointer, no schedule: 04:30 UTC Thursday is still Wednesday 11:30pm in New York.
    r = rw.resolve(season_in=SEASON, pointer_path=tmp_path / "missing.json", now=utc("2026-11-26T04:30:00"))
    assert r["week"] == "12" and r["source"] == "calendar (ET)"


def test_schedule_fallback_picks_first_open_week(tmp_path):
    r = rw.resolve(season_in=SEASON, pointer_path=tmp_path / "missing.json", games_text=WEEK12_13,
                   now=utc("2026-12-01T20:00:00"))
    assert (r["week"], r["source"]) == ("13", "nflverse schedule")


def test_finished_week_is_reported_complete(tmp_path):
    r = rw.resolve(pointer_path=pointer(tmp_path, SEASON, 12), games_text=WEEK12_13)
    assert r["week"] == "12" and r["complete"] is True
    r = rw.resolve(pointer_path=pointer(tmp_path, SEASON, 13), games_text=WEEK12_13)
    assert r["complete"] is False


def test_pointer_from_last_season_is_ignored(tmp_path):
    r = rw.resolve(season_in=SEASON, pointer_path=pointer(tmp_path, 2025, 18), games_text=WEEK12_13)
    assert r["week"] == "13"


@pytest.mark.parametrize("raw,want", [("12.0", "12"), ("pre2", "PRE2"), (" wc ", "WC")])
def test_week_input_is_normalized(tmp_path, raw, want):
    assert rw.resolve(week_in=raw, pointer_path=pointer(tmp_path, SEASON, 9))["week"] == want


# ── contest cutoff on holiday weeks ─────────────────────────────────────────

@pytest.mark.parametrize("first_game,cutoff_day", [
    ("2026-11-25", date(2026, 11, 26)),   # Thanksgiving week opened Wednesday -> that Thursday
    ("2026-11-19", date(2026, 11, 19)),   # normal Thursday opener
    ("2026-09-04", date(2026, 9, 3)),     # a Friday opener (Brazil) -> the Thursday before
])
def test_contest_cutoff_thursday(first_game, cutoff_day):
    cutoff = build_top_picks.contest_cutoff([{"gameday": first_game}])
    assert cutoff.date() == cutoff_day and (cutoff.hour, cutoff.minute) == (16, 30)


# ── Action Network public feed ──────────────────────────────────────────────

def outcome(side, value, odds, tix=None, money=None):
    o = {"side": side, "value": value, "odds": odds}
    if tix is not None:
        o["bet_info"] = {"tickets": {"percent": tix, "value": 100}, "money": {"percent": money, "value": 100}}
    return o


def feed_game(gid, away, home, splits=True, markets=("spread", "total", "moneyline")):
    s = (lambda a, b: (a, b)) if splits else (lambda a, b: (None, None))
    event = {
        "spread": [outcome("away", 3, -110, *s(40, 30)), outcome("home", -3, -110, *s(60, 70))],
        "total": [outcome("over", 44.5, -108, *s(55, 45)), outcome("under", 44.5, -112, *s(45, 55))],
        "moneyline": [outcome("away", None, 140, *s(30, 20)), outcome("home", None, -160, *s(70, 80))],
    }
    return {
        "id": gid, "start_time": "2026-12-06T18:00:00.000Z", "status": "scheduled",
        "away_team_id": 1, "home_team_id": 2,
        "teams": [{"id": 1, "abbr": away, "display_name": away.title()},
                  {"id": 2, "abbr": home, "display_name": home.title()}],
        "markets": {"15": {"event": {m: event[m] for m in markets}},
                    # another book: same lines, no splits (0/0) — must not override book 15
                    "30": {"event": {"spread": [outcome("away", 3, -105, 0, 0), outcome("home", -3, -115, 0, 0)]}}},
    }


@pytest.fixture
def week13(monkeypatch):
    """Week 13 with two unplayed games; the feed returns whatever the test puts in `games`."""
    state = {"games": []}
    monkeypatch.setattr(feed, "week_schedule", lambda season, week: {
        ("KC", "LAR"): ("20261203", False), ("JAX", "CHI"): ("20261206", False)})
    monkeypatch.setattr(feed, "_get", lambda url, *a, **k: json.dumps({"games": state["games"]}))
    return state


def test_feed_complete_week(week13):
    week13["games"] = [feed_game(1, "KC", "LA"), feed_game(2, "JAX", "CHI")]
    rows, problems, unplayed = feed.fetch_rows(SEASON, 13, log=lambda *_: None)
    assert unplayed == 2 and not problems and len(rows) == 6
    spread = next(r for r in rows if r["Market"] == "Spread")
    assert spread["Line"] == "+3 (-108) | -3 (-112)"      # median of book 15 (-110) and book 30 (-105/-115)
    assert (spread["Bets %"], spread["Money %"], spread["Diff"]) == ("40% | 60%", "30% | 70%", "+10%")


def test_feed_missing_game_is_a_problem(week13):
    week13["games"] = [feed_game(1, "KC", "LA")]
    _rows, problems, _u = feed.fetch_rows(SEASON, 13, log=lambda *_: None)
    assert any(p.startswith("JAX@CHI") for p in problems)


def test_feed_missing_splits_is_a_problem(week13):
    week13["games"] = [feed_game(1, "KC", "LA"), feed_game(2, "JAX", "CHI", splits=False)]
    _rows, problems, _u = feed.fetch_rows(SEASON, 13, log=lambda *_: None)
    assert "JAX@CHI Spread: no bets/money %" in problems


def test_feed_missing_market_is_a_problem(week13):
    week13["games"] = [feed_game(1, "KC", "LA"), feed_game(2, "JAX", "CHI", markets=("spread", "total"))]
    _rows, problems, _u = feed.fetch_rows(SEASON, 13, log=lambda *_: None)
    assert "JAX@CHI Moneyline: no line" in problems


def run_main(monkeypatch, tmp_path, week):
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data" / "current_week.json").write_text(json.dumps({"season": SEASON, "week": str(week)}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["feed", str(week)])
    try:
        feed.main()
        code = 0
    except SystemExit as exc:
        code = exc.code
    return code, sorted(p.name for p in (tmp_path / "data").glob("action_all_markets_*"))


def test_incomplete_feed_writes_nothing_and_fails(week13, monkeypatch, tmp_path):
    week13["games"] = [feed_game(1, "KC", "LA")]
    code, files = run_main(monkeypatch, tmp_path, 13)
    assert code == 1 and files == []


def test_finished_week_is_not_a_failure(monkeypatch, tmp_path):
    # Dec 1 2026: Tuesday's run asked for Week 12 before grading advanced the week.
    monkeypatch.setattr(feed, "week_schedule", lambda s, w: {("CAR", "TB"): ("20261130", True)})
    monkeypatch.setattr(feed, "_get", lambda *a, **k: json.dumps({"games": []}))
    code, files = run_main(monkeypatch, tmp_path, 12)
    assert code == 0 and files == []


def test_complete_feed_writes_the_scrape_file(week13, monkeypatch, tmp_path):
    week13["games"] = [feed_game(1, "KC", "LA"), feed_game(2, "JAX", "CHI")]
    code, files = run_main(monkeypatch, tmp_path, 13)
    assert code == 0 and len(files) == 1
    rows = list(csv.DictReader(open(tmp_path / "data" / files[0])))
    assert len(rows) == 6 and list(rows[0]) == feed.COLUMNS


# ── stale week folders ──────────────────────────────────────────────────────

def test_stale_stage_from_an_old_dry_run_is_ignored(tmp_path):
    # Week 10 2026 held an August dry run's `final` stage next to the real November stages.
    (tmp_path / "metadata.json").write_text(json.dumps({"stages": [
        {"stage": "final", "timestamp": "2026-08-12T10:00:00"},
        {"stage": "initial", "timestamp": "2026-11-11T09:00:00"},
        {"stage": "update", "timestamp": "2026-11-13T18:00:00"},
    ]}))
    fresh = master.fresh_stages(str(tmp_path))
    assert "final" not in fresh and {"initial", "update"} <= fresh


# ── angle tracker ───────────────────────────────────────────────────────────

import track_angles as ta  # noqa: E402


def _game(gid, week, day, away, home, spread, total, hs="", as_="", weekday="Sunday", time="13:00"):
    return {"game_id": gid, "season": "2026", "game_type": "REG", "week": str(week), "gameday": day,
            "gametime": time, "weekday": weekday, "away_team": away, "home_team": home, "home_score": hs,
            "away_score": as_, "spread_line": str(spread), "total_line": str(total), "div_game": "0"}


def test_contender_vs_bad_needs_week_13_and_records():
    games = []
    # 10 weeks: KC wins all, NYJ loses all
    for w in range(1, 11):
        games.append(_game(f"a{w}", w, f"2026-09-{10 + w:02d}", "KC", f"T{w}", -3, 44, hs="10", as_="20"))
        games.append(_game(f"b{w}", w, f"2026-09-{10 + w:02d}", "NYJ", f"U{w}", 3, 44, hs="20", as_="10"))
    games.append(_game("x", 13, "2026-12-06", "NYJ", "KC", 10, 44, hs="31", as_="10"))
    games.append(_game("y", 12, "2026-11-29", "NYJ", "KC", 10, 44, hs="31", as_="10"))
    p = ta.plays(games, ta.team_form(games), {}, {})
    hits = [x for x in p if x["angle"] == "contender_vs_bad"]
    assert [x["week"] for x in hits] == [13]                    # week 12 game not counted
    assert hits[0]["bet"].startswith("KC") and hits[0]["result"] is True   # won by 21, laid 10


def test_yahoo_fade_takes_the_side_the_crowd_did_not():
    g = _game("z", 5, "2026-10-05", "SF", "LA", 3.5, 45, hs="17", as_="20")   # LAR fav 3.5, SF wins by 3
    yahoo = {(5, frozenset({"LAR", "SF"})): {"fav": "LAR", "dog": "SF", "fav_pct": "60", "spread": "3.5"}}
    p = [x for x in ta.plays([g], ta.team_form([g]), yahoo, {}) if x["angle"] == "yahoo_crowd_fade"]
    assert p[0]["bet"].startswith("SF") and p[0]["result"] is True        # crowd on LAR -3.5, fade SF +3.5


def test_unfinished_games_get_no_score(monkeypatch):
    """Dec 24 2026: ESPN returns score "0" for scheduled games; the site showed all of Week 16 as 0-0 finals."""
    import pandas as pd

    def ev(away, home, a, h, completed):
        return {"competitions": [{"status": {"type": {"completed": completed}}, "competitors": [
            {"homeAway": "away", "team": {"abbreviation": away}, "score": a},
            {"homeAway": "home", "team": {"abbreviation": home}, "score": h}]}]}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"events": [ev("HOU", "PHI", "0", "0", False), ev("SF", "LAC", "31", "21", True)]}

    monkeypatch.setattr(master.requests, "get", lambda *a, **k: Resp())
    df = pd.DataFrame({"matchup_key": ["HOU@PHI", "SF@LAC"]})
    out = master.attach_results(df, 2026, 16, "REG")
    hou, sf = out.iloc[0], out.iloc[1]
    assert hou["away_score"] is None and hou["home_score"] is None
    assert (sf["away_score"], sf["home_score"], sf["final_total"]) == (31, 21, 52)
