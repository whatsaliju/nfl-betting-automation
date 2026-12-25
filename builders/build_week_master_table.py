#!/usr/bin/env python3

import json
import os
import sys
import requests
import pandas as pd
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from analyzers.nfl_common import espn_season_type, espn_week, normalize_matchup_key, normalize_season_type


# -----------------------------
# CONFIG
# -----------------------------
DATA_DIR = "data"
OUTPUT_BASE = os.path.join("data", "historical")
ESPN_SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"

# -----------------------------
# PLAYOFF WEEK HANDLING
# -----------------------------
PLAYOFF_LABEL_TO_ESPN_WEEK = {
    "WC": 1,
    "DIV": 2,
    "CONF": 3,
    "CON": 3,
    "SB": 4,
}

# PRESEASON WEEK HANDLING (PRE1/PRE2/PRE3 → ESPN seasontype=1)
PRESEASON_LABEL_TO_ESPN_WEEK = {
    "PRE1": 1,
    "PRE2": 2,
    "PRE3": 3,
    "PRE4": 4,
}


def week_key(week) -> str:
    return str(week).strip().upper()


def week_slug(week, season_type: str = None) -> str:
    key = week_key(week)
    normalized_type = builder_season_type(season_type, week)
    if normalized_type == "PRE" and not key.startswith("PRE"):
        return f"PRE{key}"
    return key


def builder_season_type(season_type, week) -> str:
    key = week_key(week)
    if key in PLAYOFF_LABEL_TO_ESPN_WEEK:
        return "POST"
    if key in PRESEASON_LABEL_TO_ESPN_WEEK:
        return "PRE"
    return normalize_season_type(season_type, key)


def espn_params_for(season: int, week, season_type: str = None):
    key = week_key(week)
    if key in PLAYOFF_LABEL_TO_ESPN_WEEK:
        return {
            "dates": season,
            "seasontype": 3,
            "week": PLAYOFF_LABEL_TO_ESPN_WEEK[key],
        }
    if key in PRESEASON_LABEL_TO_ESPN_WEEK:
        return {
            "dates": season,
            "seasontype": 1,
            "week": PRESEASON_LABEL_TO_ESPN_WEEK[key],
        }

    try:
        week_num = int(key)
    except (ValueError, TypeError):
        week_num = 1
    normalized_type = normalize_season_type(season_type, week_num)
    return {
        "dates": season,
        "seasontype": espn_season_type(normalized_type, week_num),
        "week": espn_week(normalized_type, week_num),
    }


STAGES = ["initial", "pre_tnf", "update", "lock", "pre_mnf", "final"]

def normalize_snapshot_keys(snapshot: dict) -> dict:
    normalized = {}

    for key, game in snapshot.items():
        canonical_key = normalize_matchup_key(key)

        # Preserve original key for audit / ML
        game = dict(game)
        game["original_matchup_key"] = key

        normalized[canonical_key] = game

    return normalized


# -----------------------------
# ESPN SCHEDULE (SOURCE OF TRUTH)
# -----------------------------
def fetch_week_schedule(season: int, week, season_type: str = None):
    season_type = builder_season_type(season_type, week)
    params = espn_params_for(season, week, season_type)

    r = requests.get(ESPN_SCOREBOARD_URL, params=params, timeout=10)
    r.raise_for_status()
    data = r.json()

    games = []

    for event in data.get("events", []):
        competition = event.get("competitions", [{}])[0]
        competitors = competition.get("competitors", [])

        away = home = None
        for c in competitors:
            if c.get("homeAway") == "away":
                away = c
            elif c.get("homeAway") == "home":
                home = c

        if not away or not home:
            continue

        games.append({
            "season": season,
            "season_type": season_type,
            "week": week_key(week),
            "matchup_key": normalize_matchup_key(away["team"]["abbreviation"] + "@" + home["team"]["abbreviation"]),
            "away_team": away["team"]["displayName"],
            "home_team": home["team"]["displayName"],
            "away_tla": away["team"]["abbreviation"],
            "home_tla": home["team"]["abbreviation"],
            "game": away["team"]["displayName"] + " @ " + home["team"]["displayName"],
            "kickoff_utc": event.get("date"),
        })

    return pd.DataFrame(games)


# -----------------------------
# SNAPSHOT LOADERS
# -----------------------------
def load_snapshot(path):
    if not os.path.exists(path):
        return {}

    with open(path, "r") as f:
        data = json.load(f)

    return {g["matchup_key"]: g for g in data}


STALE_STAGE_DAYS = 10


def fresh_stages(week_dir):
    """Stages whose snapshot belongs to this run of the week.

    data/week{N}/ isn't split by season, so it can hold a stage from last season or an
    old dry run (Week 10 2026 had an August 'final' with another schedule's 14 games).
    A stage older than STALE_STAGE_DAYS before the newest stage in metadata.json is
    ignored, and so is a stage file metadata.json doesn't list. Without metadata.json
    every stage is used.
    """
    meta_path = os.path.join(week_dir, "metadata.json")
    try:
        with open(meta_path) as f:
            entries = json.load(f).get("stages", [])
    except (OSError, ValueError, AttributeError):
        return set(STAGES)
    stamps = {}
    for e in entries:
        try:
            stamps[e["stage"]] = datetime.fromisoformat(str(e["timestamp"])[:19])
        except (KeyError, ValueError, TypeError):
            continue
    if not stamps:
        return set(STAGES)
    newest = max(stamps.values())
    stale = {s for s, ts in stamps.items() if ts < newest - timedelta(days=STALE_STAGE_DAYS)}
    # The analyzer records every stage it writes, so a stage file metadata.json doesn't
    # list is left over from an older run (2025 Weeks 13 and 15 had initial/update/lock
    # files with no metadata at all).
    stale |= {s for s in STAGES if s not in stamps and os.path.exists(os.path.join(week_dir, f"{s}.json"))}
    for s in sorted(stale):
        when = f"from {stamps[s]:%Y-%m-%d}" if s in stamps else "not in metadata.json"
        print(f"  ⚠️  Ignoring stale '{s}' snapshot ({when}; newest stage {newest:%Y-%m-%d}).")
    return set(STAGES) - stale


def load_source_health(path):
    if not os.path.exists(path):
        return {}
    with open(path, "r") as f:
        return json.load(f)


def attach_snapshot(df, snapshot, prefix):
    df["has_" + prefix] = False

    fields = [
        "classification",
        "classification_label",
        "recommendation",
        "tier_score",
        "total_score",
        "confidence",
        "model_version",
        "signal_classification",
    ]

    for field in fields:
        df[prefix + "_" + field] = None
    for field in [
        "pick_market",
        "pick_side",
        "selector_score",
        "pick_reasons",
        "recommendation_trace",
        "data_quality_status",
        "unsafe_sources",
        "degraded_sources",
        "sharp_spread_line",
        "sharp_total_line",
        "sharp_moneyline_line",
    ]:
        df[prefix + "_" + field] = None

    for idx, row in df.iterrows():
        key = row["matchup_key"]
        if key not in snapshot:
            continue

        g = snapshot[key]
        df.at[idx, "has_" + prefix] = True

        for field in fields:
            df.at[idx, prefix + "_" + field] = g.get(field)
        pick = g.get("pick_metadata") or {}
        df.at[idx, prefix + "_pick_market"] = pick.get("market")
        df.at[idx, prefix + "_pick_side"] = pick.get("side")
        score = pick.get("score")
        if score is None and pick.get("market") == "none":
            # PASS games record per-market scores as spread_score/total_score; use the best one
            cands = [pick.get("spread_score"), pick.get("total_score")]
            score = max((s for s in cands if s is not None), default=None)
        df.at[idx, prefix + "_selector_score"] = score
        df.at[idx, prefix + "_pick_reasons"] = "; ".join(pick.get("reasons", []))
        trace = g.get("recommendation_trace") or pick.get("trace") or {}
        df.at[idx, prefix + "_recommendation_trace"] = json.dumps(trace, sort_keys=True)
        data_quality = g.get("data_quality") or {}
        df.at[idx, prefix + "_data_quality_status"] = data_quality.get("status")
        df.at[idx, prefix + "_unsafe_sources"] = ", ".join(data_quality.get("unsafe_sources", []))
        df.at[idx, prefix + "_degraded_sources"] = ", ".join(data_quality.get("degraded_sources", []))
        sharp = g.get("sharp_analysis") or {}
        df.at[idx, prefix + "_sharp_spread_line"] = (sharp.get("spread") or {}).get("line") or ""
        df.at[idx, prefix + "_sharp_total_line"] = (sharp.get("total") or {}).get("line") or ""
        df.at[idx, prefix + "_sharp_moneyline_line"] = (sharp.get("moneyline") or {}).get("line") or ""

    return df


def attach_source_health(df, source_health, prefix):
    df[prefix + "_source_health_status"] = source_health.get("status")
    df[prefix + "_source_health_warnings"] = "; ".join(
        source_health.get("critical_warnings", []) + source_health.get("warnings", [])
    )
    df[prefix + "_source_health_degraded_sources"] = ", ".join(source_health.get("degraded_sources", []))
    df[prefix + "_source_health_unsafe_sources"] = ", ".join(source_health.get("unsafe_sources", []))
    df[prefix + "_source_health_reference_time"] = source_health.get("analysis_reference_time")
    return df


# -----------------------------
# RESULTS ATTACHMENT
# -----------------------------
def attach_results(df, season, week, season_type: str = None):
    season_type = builder_season_type(season_type, week)
    params = espn_params_for(season, week, season_type)

    r = requests.get(ESPN_SCOREBOARD_URL, params=params, timeout=10)
    r.raise_for_status()
    data = r.json()

    score_map = {}

    for event in data.get("events", []):
        competition = event.get("competitions", [{}])[0]
        competitors = competition.get("competitors", [])

        away = home = None
        for c in competitors:
            if c.get("homeAway") == "away":
                away = c
            elif c.get("homeAway") == "home":
                home = c

        if not away or not home:
            continue

        key = normalize_matchup_key(away["team"]["abbreviation"] + "@" + home["team"]["abbreviation"])

        # ESPN reports score "0" for games that haven't kicked off or are in progress;
        # only a finished game has a result (Dec 2026: every Week 16 game showed "0-0").
        status = (competition.get("status") or event.get("status") or {}).get("type") or {}
        if not status.get("completed"):
            continue

        score_map[key] = {
            "away_score": int(away.get("score", 0)),
            "home_score": int(home.get("score", 0))
        }

    df["away_score"] = None
    df["home_score"] = None
    df["final_margin"] = None
    df["final_total"] = None

    for idx, row in df.iterrows():
        key = row["matchup_key"]
        if key not in score_map:
            continue

        a = score_map[key]["away_score"]
        h = score_map[key]["home_score"]

        df.at[idx, "away_score"] = a
        df.at[idx, "home_score"] = h
        df.at[idx, "final_margin"] = a - h
        df.at[idx, "final_total"] = a + h

    return df


def freeze_started_games(df, existing, now=None):
    """Keep each started game's engine fields as they were at its last pregame build.

    Runs after kickoff analyze in-game lines; nothing can be bet then, so those
    runs must not change the game's pick or lines.
    """
    if existing is None or "kickoff_utc" not in df.columns:
        return df
    now = now or pd.Timestamp.now(tz="UTC")
    prefixes = tuple(f"{st}_" for st in STAGES)
    stage_cols = [c for c in df.columns if c.startswith(prefixes) or c in {f"has_{st}" for st in STAGES}]
    ex = existing.set_index("matchup_key")
    frozen = 0
    for idx, row in df.iterrows():
        ko, mk = row.get("kickoff_utc"), row["matchup_key"]
        if not isinstance(ko, str) or not ko or mk not in ex.index or pd.Timestamp(ko) > now:
            continue
        for c in stage_cols:
            if c in ex.columns:
                df.at[idx, c] = ex.at[mk, c]
            else:
                df.at[idx, c] = False if c.startswith("has_") else None
        frozen += 1
    if frozen:
        print(f"🔒 Kept pregame engine fields for {frozen} game(s) already kicked off")
    return df


# -----------------------------
# MAIN BUILDER
# -----------------------------
def augment_from_snapshots(df, week_dir, season, season_type, week_key_str, stages=STAGES):
    """Add games found in analytics snapshots that ESPN's scoreboard didn't return."""
    known_keys = set(df["matchup_key"].values)
    new_rows = []
    for stage in stages:
        snap = normalize_snapshot_keys(load_snapshot(os.path.join(week_dir, f"{stage}.json")))
        for mk, game_data in snap.items():
            if mk in known_keys:
                continue
            parts = mk.split("@") if "@" in mk else [mk, mk]
            new_rows.append({
                "season": season,
                "season_type": season_type,
                "week": week_key_str,
                "matchup_key": mk,
                "away_team": game_data.get("away") or parts[0],
                "home_team": game_data.get("home") or (parts[1] if len(parts) > 1 else ""),
                "away_tla": parts[0],
                "home_tla": parts[1] if len(parts) > 1 else "",
                "game": game_data.get("matchup") or mk,
            })
            known_keys.add(mk)
    if new_rows:
        print(f"  ℹ️  Augmenting schedule with {len(new_rows)} games found in analytics (not in ESPN).")
        df = pd.concat([df, pd.DataFrame(new_rows)], ignore_index=True)
    return df


def build_week_master(season: int, week, season_type: str = None):
    season_type = builder_season_type(season_type, week)
    key = week_key(week)
    slug = week_slug(week, season_type)
    print(f"📅 Fetching authoritative schedule for {season} Week {key}...")
    df = fetch_week_schedule(season, week, season_type)

    week_dir = os.path.join(DATA_DIR, "week" + slug)

    live = fresh_stages(week_dir)
    schedule_known = len(df) > 0

    # Augment ESPN schedule with any games present in analytics but missing from ESPN
    df = augment_from_snapshots(df, week_dir, season, season_type, key,
                                stages=[s for s in STAGES if s in live])

    print("📥 Loading snapshots...")
    print("🧩 Attaching snapshots...")
    for stage in STAGES:
        if stage not in live:
            df = attach_snapshot(df, {}, stage)
            df = attach_source_health(df, {}, stage)
            continue
        snapshot = normalize_snapshot_keys(load_snapshot(os.path.join(week_dir, f"{stage}.json")))
        source_health = load_source_health(os.path.join(week_dir, f"{stage}_source_health.json"))
        df = attach_snapshot(df, snapshot, stage)
        df = attach_source_health(df, source_health, stage)

    print("🏈 Attaching results...")
    df = attach_results(df, season, week, season_type)

    os.makedirs(OUTPUT_BASE, exist_ok=True)
    out_path = os.path.join(OUTPUT_BASE, f"week{slug}_master.csv")
    out_json_path = os.path.join(OUTPUT_BASE, f"week{slug}_master.json")

    existing = pd.read_csv(out_path) if os.path.exists(out_path) else None
    if existing is not None and "season" in existing.columns and len(existing):
        if set(existing["season"].dropna().astype(int)) - {int(season)}:
            print(f"  ⚠️  Existing {os.path.basename(out_path)} is from another season; starting fresh.")
            existing = None
    if existing is not None:
        # Only games on this week's schedule (or fresh snapshots) carry over, and stale
        # stages don't come back through combine_first.
        if schedule_known:
            dropped = sorted(set(existing["matchup_key"]) - set(df["matchup_key"]))
            if dropped:
                print(f"  ⚠️  Dropping {len(dropped)} games not on this week's schedule: {', '.join(map(str, dropped))}")
            existing = existing[existing["matchup_key"].isin(set(df["matchup_key"]))]
        stale_cols = [c for c in existing.columns
                      if any(c.startswith(f"{st}_") or c == f"has_{st}" for st in STAGES if st not in live)]
        existing = existing.drop(columns=stale_cols)
    if existing is not None:
        # Prevent dtype coercion during combine_first: pandas upcasts an all-NaN
        # column to float64 which silently converts any string values to NaN.
        # Force JSON-string and other object columns to stay as object dtype.
        for col in existing.columns:
            if col.endswith("_recommendation_trace") or col.endswith("_pick_reasons"):
                existing[col] = existing[col].astype(object)
        for col in df.columns:
            if col.startswith(tuple(f"{st}_" for st in STAGES)):
                df[col] = df[col].astype(object)
        df = freeze_started_games(df, existing)
        # Results always come from this run's ESPN read: an unfinished game must stay blank
        # even if an older master (written before the completed-only check) carried 0-0.
        result_cols = ["away_score", "home_score", "final_margin", "final_total"]
        fresh_results = df.set_index("matchup_key")[result_cols].astype(object)
        df = (
            df.set_index("matchup_key")
              .combine_first(
                  existing.set_index("matchup_key")
              )
              .reset_index()
        )
        df[result_cols] = fresh_results.reindex(df["matchup_key"]).to_numpy()
    df = df.sort_values("matchup_key").reset_index(drop=True)
    df.to_csv(out_path, index=False)
    df.to_json(out_json_path, orient="records", indent=2)

    print("✅ Master table written to:", out_path)
    print("✅ Master JSON written to:", out_json_path)


# -----------------------------
# CLI
# -----------------------------
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Build master table for NFL week (supports regular season 1-18 and playoffs WC/DIV/CONF/SB)"
    )
    parser.add_argument("--season", type=int, required=True)
    parser.add_argument("--week", required=True, help="Week number (1-18/19-22) or playoff round (WC/DIV/CONF/SB)")
    parser.add_argument("--season-type", default=None, help="REG or POST. Defaults to POST for weeks above 18.")
    args = parser.parse_args()

    build_week_master(args.season, args.week, args.season_type)
