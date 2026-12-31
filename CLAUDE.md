# Claude Session Memory

## Project Identity
- **Repo**: `whatsaliju/nfl-betting-automation`
- **Owner**: Liju Varughese (lvarughese@gmail.com)
- **Dev branch**: `claude/warps-nfl-empirical-run-p2Nbd` — always reset from main after a merge with `git push --force-with-lease`

## Deployment Architecture (critical — do not confuse these)

### NFL Signal → Cloudflare Pages
- URL: **`https://nflsignal.com`** (custom domain; `nflsignal.pages.dev` is the underlying pages.dev address)
- Serves `site/dist/index.html` as the NFL Signal landing page
- Deployed automatically on push to `main` via Cloudflare Pages integration
- Deep links: `/matrix.html` (board app), `/warps.html` (WARPS model), `/matrix.html#command`, `#pickem`, `#edges`, `#survivor`, `#scout`

### lijuvarughese.com → Bluehost (SSH deploy)
- Workflow: `.github/workflows/10_bluehost_labs_deploy.yml`
- SSH target: `/home/lijuvaru/public_html/` (Bluehost shared hosting)
- **Key step**: before upload, workflow runs `cp dist/liju.html dist/index.html` so the personal hub is the root page
- Preserves `ytts/` subfolder on the server (financial dashboards live there)
- Secrets: `BLUEHOST_SSH_KEY`, `BLUEHOST_HOST`, `BLUEHOST_USER`, `BLUEHOST_PORT`

## Vite Build Entries (`site/vite.config.ts`)
```
main   → index.html    (NFL Signal landing — Cloudflare root)
matrix → matrix.html   (board app)
warps  → warps.html    (WARPS model/paper)
liju   → liju.html     (personal hub — Bluehost root after cp swap)
```

## Personal Hub (`lijuvarughese.com`)
- Entry: `site/liju.html` → `site/src/liju-main.tsx` → `site/src/PersonalApp.tsx`
- Styles: `site/src/personal.css` (Barlow Condensed + Barlow, dark/light themes, card left-border accents)
- Sections:
  - **Sports Analytics**: NFL Signal (navy, links to `nflsignal.com`), WARPS-NFL™ (red, links to `nflsignal.com/warps.html`)
  - **Financial Research**: Val Cap Quant (green, links to `ytts/research_dashboard_app.html`, `ytts/longhold_dashboard.html`)

## NFL Signal Landing (`nflsignal.com`)
- Entry: `site/index.html` → `site/src/main.tsx` → `site/src/LandingApp.tsx`
- Styles: `site/src/landing.css`
- Theme: NFL Shield palette — navy `#013369`, red `#D50A0A`, ground `#f6f8fc`, border `#dce5f0`
- Hero: "NFL analysis. 26 seasons deep." — Seven tool cards, no direct CTAs
- 7 tool cards mapping user goals to app features:
  1. Season Matrix (`matrix.html#matrix`) — "See the full 2026 season at a glance"
  2. Weekly Picks (`matrix.html#command`) — "What should I bet this week?"
  3. Pick'em (`matrix.html#pickem`) — "Who wins straight-up for my pool?"
  4. Survivor Pool (`matrix.html#survivor`) — "Which team do I pick for Survivor?"
  5. Edge Board (`matrix.html#edges`) — "Which games have real value on the spread?"
  6. Schedule & Scout (`matrix.html#scout`) — "What does my team's schedule look like?"
  7. Track Record & Model (`warps.html`) — "Can I trust this model?"

## Board App (`matrix.html`)
- Pick'em completed-game detection: `isCompleted = g.away_score != null && g.home_score != null`
- Completed games show Final badge + score; betting sections hidden for completed games
- Tiebreaker table excludes completed games
- CSS classes for completed games: `.pickem-final`, `.pk-final-badge`, `.pk-score`, `.pk-winner`, `.pk-loser`
- WSH/WAS normalization: `normalizeTla()` maps WSH→WAS
- UTC→ET: `utcToEt()` applies -4h EDT offset for game grouping

## TLA Canonical Form (critical — WSH/WAS is a recurring trap)
- **Canonical TLA for Washington is WAS everywhere** (NFL.com, Odds API, Action Network all use WAS)
- ESPN scoreboard API returns WSH — `canonical_team()` in `analyzers/nfl_common.py` normalizes WSH→WAS at line 73-74
- `normalize_matchup_key()` (also in `nfl_common.py`) uses `canonical_team()` — all matchup key construction goes through this
- `build_week_master_table.py` removed its `MATCHUP_KEY_ALIASES` (was converting WAS→WSH, the wrong direction); replaced with `normalize_matchup_key()`
- `graders/grade_week_results.py` wraps ESPN key in `normalize_matchup_key()` so score lookups match master CSV
- `analysis/join_model_and_actuals.py` maps "Washington Commanders"→"WAS"
- Other scripts (`backtest_historical_engine.py`, `build_historical_market_spine.py`, etc.) carry their own `WSH→WAS` alias dicts — now redundant but harmless
- `builders/build_matrix_engine_feed.py` has defensive WSH→WAS in `canonical_tla()` and `team_division()` — also harmless

## WARPS Data Pipeline

### Key Files
- `data/historical/warps_{season}_market_overlay.csv` — per-game WARPS fair values + market lines; season-named (e.g. `warps_2026_market_overlay.csv`)
- `site/src/data/warpsMarketOverlay.json` — same data as JSON for the React overlay panel
- `data/historical/warps_edge_log.csv` — weekly performance log: every priced game's edge, engine confirmation, and outcomes (cover/miss/push)
- `data/historical/week{N}_master.json` — master record per game with all stage data (initial/update/lock/final); contains `{stage}_sharp_spread_line`, `{stage}_sharp_total_line`, `{stage}_sharp_moneyline_line`

### Key Scripts
- `scripts/patch_overlay_from_master.py` — reads master JSON sharp lines and patches overlay CSV: updates market spreads/ML, adds `market_total` column, recomputes edges. Stage preference: lock→update→initial. Does NOT add fair_total (WARPS R²=0.002 vs totals = no signal).
- `scripts/log_warps_edge_performance.py` — appends one row per priced game after grading; idempotent (removes existing week rows before appending). Run by Workflow 6 (Grade Week Results).
- `scripts/refresh_warps_market_overlay.py` — full rebuild from WARPS priors + Odds API (or `--fair-line-only`). Writes both CSV and JSON.

- `data/historical/warps_{season}_inseason_adjustments.csv` — manual rating changes the scores can't see yet (team, wins_delta in 17-game wins, from_week, to_week blank = open, reason). Applied by `update_warps_inseason.py` (Wf 11) to games in that week range. 2026: PHI −1.5 from Week 7 (Hurts out, blood clot; McKee starting) — set to_week when Hurts returns.
- Blend check (2015–2025, through Week 6): preseason weighted as 4–8 games is the best rest-of-season win predictor (RMSE 0.194 vs 0.208 preseason-only, 0.246 record-only), but no blend beats the closing spread after Week 6 (48.8–50.2%). WARPS spread edges after Week 5 went 50% on 2000–2025. Edge Board and the WARPS badge label spread edges "info only" after Week 5.

### Overlay Schema
Key columns: `season`, `week`, `matchup_key`, `fair_home_spread`, `fair_away_spread`, `home_win_prob`, `away_win_prob`, `market_home_spread`, `market_away_spread`, `market_home_moneyline`, `market_away_moneyline`, `market_total` (added PR#189), edge columns, `status` (priced/fair_line_only), `source`

### WARPS 2026 live check (Dec 3 2026, through Week 12) — inputs for the post-season paper update
- Flagship = 3-model consensus at avg edge ≥1.5 (paper: 2003–2020 52.6%, n=19). 2026 has 8: Unders LAC 10.5, BAL 11.5, DAL 9.5, GB 10.5 (sim P(cash) 100/100/99/91%) vs Overs IND 7.5, ARI 4.5, MIA 4.5, NE 9.5 (1/61/6/38%) → ~4.9 of 8 expected. 2-model tiers ~3.3 of 9.
- Preseason projections vs simulated final wins: WARPS MAE 2.43, Vegas line 2.28 (paper: Vegas 2.216 vs WARPS 2015–25, beats Vegas 2/11 seasons). Preseason rating vs in-season margin rating r = 0.59 (market rating 0.87). Biggest misses: too high LAC/IND/ARI/BAL/TEN/MIA, too low CIN/SF/JAX/BUF/KC/CHI.
- In-season: straight-up picks 117-60 (66.1%; Wk 1–5 67.5%) vs favorites ~69%; spread edges Wk 1–5 9-6, Wk 6–12 47-53, no gain with edge size.
- v2.3 alone vs nflverse Vegas win totals 2003–2020 (552 team-seasons): Over edges ≥1 26-27, Under ≤−1 41-47, ≥1.5 10-10 / 13-17 — the 2026 "Unders hit, Overs miss" split is not a historical pattern (2003–11 Overs 55%, 2012–20 Overs 42%; low-line ≤6.5 Overs 14-10).
- Paper update plan (after the season): add a 2026 out-of-sample section (final MAE vs Vegas, card by tier, flagship record), an in-season-role section (SU vs favorites, spread-edge decay by week), refresh header KPIs; no new WARPS angle unless it survives 2003–2025 + 2026.

### WARPS Model Limitations
- **Total predictions**: R²=0.002 across 3,028 games (2015–2025). WARPS does not generate meaningful fair totals. `market_total` is shown but no total edge is computed.
- **Win probability**: Pythagorean expectation — beats statistical baseline in 25 of 26 seasons.

## Workflow Chain (trigger order)
1. **Wf 1** `1_referee_collection.yml` — polls Tue 10a/2p/6p and Wed 9a/noon/3p ET for Football Zebras' own page for the week (strict, no date-matched fallback) → once found, commits referee/SDQL data → fires `referee-data-ready`; later runs stand down once `week{N}_referees.csv` has ≥10 rows; the Wed 3pm run allows fallbacks and starts the pipeline regardless. Refs posted by Tue evening in Weeks 1 and 4 of 2026. Target week = `data/current_week.json` (date formula only as a fallback) since Nov 26 2026: GitHub ran the Wed 3pm cron ~5h late, the date formula used the runner's UTC clock (already Thursday) and started a bogus "Week 13" pipeline during Week 12.
2. **Wf 2** `2_initial_market_data.yml` — `referee-data-ready` → scrapes Action Network → fires `initial-market-data`
3. **Wf 3** `3_market_update.yml` — dispatched on time by Claude Code scheduled tasks "NFL market update — <day> <time> ET (<stage>)" (Tue 3:52p update, Wed 8:52a opening, Thu 4:22p pre_tnf (right after the contest posts lines, by 2pm MT / 4pm ET), Thu 6:52p pre_tnf, Fri 5:22p update, Sat 8:52p update, Sun 8:22a lock, Sun 11:42a final, Sun 3:07p update, Sun 6:57p update, Mon 6:52p pre_mnf; runs after inactives (90 min before kickoff) and Friday's final injury report; Aug–Feb; a full run takes ~5 min), which fire into the dev session and call workflow_dispatch; GitHub crons remain as a backup and skip if a dispatched run started in the last 3h (GitHub crons ran 2–8h late in 2026) → scrapes lines + lineups → fires `market-data-ready`
4. **Wf 4.5** `4.5_enhanced_pro_workflow.yml` — `initial-market-data` or `market-data-ready` → runs engine → builds master JSON → **patches overlay CSV** → **rebuilds warpsMarketOverlay.json** → builds matrix feed → commits `data/` + `site/src/data/` → fires `analysis-complete`
5. **Wf 5** `5_conversational_email.yml` — `analysis-complete` → sends betting card email (no commit) only at decision points (`_decision_point()` in `send_betting_card_email.py`): the week's first initial run (first look, once per week via an Actions cache marker `first-look-{season}-wk{week}`); always Thu noon–5pm ET (contest lines), Fri after 4pm ET (final injury report), Sun before 1pm ET when a game kicks off within 2.5h (after inactives for 9:30 / 1pm); and Thu evening / Sun afternoon-evening / Mon only when there's a play on a game kicking off within 3h (TNF, 4pm window, SNF, MNF); Wed / Fri / Sat and Thu before noon whenever any game kicks off within 3h (Thanksgiving, Black Friday, late-season Saturdays — added Nov 24 2026). Holiday weeks need one-off Wf 3 runs ~90 min before those kickoffs (scheduled as one-off tasks). Other runs refresh the site silently; a manual Wf 5 run always sends. Each email has an "Injury & lineup changes" section: latest `data/action_injuries_*.csv` vs the previous day's file, and starting-QB changes from the week's first vs latest `rotowire_lineups_week{N}_*.csv`, limited to teams whose games haven't kicked off. Wf 4.5's nfl_reporter Wednesday email is manual-only. Tuesday sends only the Wf 6 Grade results email (Wf 6 Perf emails only on manual runs).
6. **Wf 6 Perf** `6_update-performance.yml` — Tue schedule → updates performance report → fires `performance-complete`
7. **Wf 6 Grade** `6. Grade Week Results.yml` — `performance-complete` → grades results → logs edge performance → rebuilds matrix feed → commits → fires `grades-complete`
8. **Wf 9** `9. analysis-model-vs-actuals.yml` — `grades-complete` → model vs actuals analysis
9. **Wf 11** `11_refresh_warps_market_overlay.yml` — daily 9:15am ET → full overlay rebuild from Odds API → **patches with master sharp lines** → rebuilds JSON → commits
10. **Wf 8** `8_matrix_site_build.yml` — push to main (path filter: `site/**`, engine feed, overlay CSV) → builds static site
11. **Wf 10** `10_bluehost_labs_deploy.yml` — push to main (same path filter) → deploys to Bluehost

12. **Wf 13** `13_pipeline_watchdog.yml` — emails Liju (`scripts/pipeline_watchdog.py`) right away when a watched pipeline workflow fails (`workflow_run`), and twice daily (10:37am / 6:37pm ET, Aug–Feb) checks: failed runs in the last 26h, week pointer not advanced 30h after the week's last game is final, feed week ≠ `current_week.json`, newest scrape > 3 days old, no `week{N}_referees.csv` from Wed 4pm ET on, site games for the week that aren't on the nflverse schedule. Added Nov 12 2026 after Wf 6 failed on Python 3.9 (Ubuntu 26.04 runners dropped it) and the site sat on Week 9 for three days; all workflows now pin Python 3.11+.

13. **Wf 15** `15_preflight_check.yml` — Mon 9:07pm and Wed 7:37am ET (Aug–Feb) + on PRs touching it: `scripts/preflight_check.py` checks the Action Network feed (complete week, or the next week if this one is final), nflverse, Football Zebras, RotoWire, the Odds API key/credits (free `/sports` endpoint, fails under 100), and a Gmail sign-in (sends nothing); emails the problems to the pipeline's own Gmail account and fails the run. PR runs set `PREFLIGHT_NO_EMAIL`.
14. **Wf 0b** `0b_scenario_tests.yml` — every PR (and pushes to main touching code): `tests/test_scenarios.py` replays what broke in 2026 with fixtures, no network: late UTC cron vs the week pointer, calendar fallback on ET, finished week, stale pointer season, Thanksgiving contest cutoff, incomplete/missing-splits/missing-game Action Network feed, finished week not failing, stale dry-run stage.

### Week resolution (Dec 2 2026)
- **`scripts/resolve_week.py`** is the one answer to "which week": `--week` input → `data/current_week.json` (season-gated) → nflverse schedule (earliest week with an unplayed game) → calendar on **US Eastern** time. Also prints `complete=true` when every game of the week is final. Wf 1 (regular season; preseason branch unchanged), Wf 1b, Wf 2 (replaced `ls -t` of referee files — mtimes are meaningless in a fresh checkout) and Wf 3 use it.
- Wf 2/3 scrape step retries once after 10 minutes before failing.
- Dec 2 2026: all workflows moved off Node 20 actions — checkout@v5, setup-python@v6, cache@v5, upload-artifact@v5, setup-node@v5, peter-evans/repository-dispatch@v4.

### Seasonal Maintenance (start of each season)
- **Run `14 New Season Rollover`** (workflow_dispatch: season = new year, reset_week on) before the preseason: `scripts/archive_season.py` moves last season's `data/week*/` folders and `data/historical/week*_master.*` to `data/archive/before_{season}/` (weekPRE* untouched) and resets `current_week.json` to Week 1. The watchdog emails a reminder in August if `current_week.json` is still on last season.
- Update `warps_2026_market_overlay.csv` path filters in `8_matrix_site_build.yml` and `10_bluehost_labs_deploy.yml` to the new season year
- Build new `warps_{season}_game_priors.csv` for the new season
- `validate_engine_contracts.py` has hardcoded schedule dates for known seasons — add new season's Week 1 date

### Engine (`analyzers/nfl_pro_analyzer.py`, config `config/model_config.json`, version 2026.9)
- Hand-tuned rules, not fitted. Spread score = sharp (0-3) + team rating (0-2), max 5; threshold 3-4 plus calendar/injury/WARPS adjustments, **capped at 5** (`max_spread_score`). Total score = |sharp total| + weather context; threshold 3. `config/model_config.json` overrides the code defaults — change both.
- Oct 21 2026 review fixes: week 7 +2 penalty removed (made spreads unpickable); injury side corrected (score = home - away, positive → AWAY); referee ATS <=35 branch reachable; referee O/U weight 0 (also gated out of totals).
- Known, left as is: SituationalAnalyzer never receives game_time (primetime/travel rules dormant); week 15+ -1 applies to every game; calendar/WARPS hard blocks were mined on WARPS-edge picks, not sharp picks; the only full-engine replay (2025 Wk 11-18, 14-4) predates most rules and leaks referee data.

### History Model (research only, not on the betting card)
- `scripts/build_history_model.py [--games games.csv]` — numpy-only L2 logistic models, walk-forward 2008–2025 (train 2003..S-1; 2000–2002 only seed referee history), 2026 scored by the 2003–2025 model; graded at the closing line (break-even 52.4%). Writes `data/backtests/history_model/{summary.json,report.md,predictions_2026.csv}`.
- WARPS enters as `warps_edge` + `warps_edge_decay` (edge × (18 − week)/17), so its weight fades by week; no hard Week 5 cut. On 2000–2025, WARPS edges ≥1.5 went 52.6% Wk 1–3, 52.4% Wk 4–5, 51.9% Wk 6–8, 50.5% Wk 9–12, 48.8% Wk 13+ (the 2015–2025 "Weeks 1–5 = 54%" did not replicate on 2000–2014).
- Oct 25 2026 results, 2008–2025 at 53%+: sides lean 444-426 (51.0%, 9/18 seasons) — about break-even; totals lean (`wind`, `under_start`, O/U form, `late_season` Wk 10–14, `primetime` SNF/MNF) 930-800 (53.8%, 11/18), 55%+ 399-311 (56.2%). Full models don't beat a coin flip. Lean inputs were chosen after seeing the data, so 2026 is the clean test.

### Learning Model (Model view — second opinion, not on the betting card)
- `scripts/build_learning_model.py [games.csv]` — 2026 layer on top of the history lean models: logistic with the history logit as offset, new inputs `sharp_home`/`sharp_over` (Action Network money% − bets%, last pregame read from `data/action_all_markets_{season}-*.csv`) and `move_home`/`move_total` (now vs first line in `engine_line_snapshots_{season}.csv`). Weights start at 0 with L2 = 150 pseudo-games, so a few weeks only nudge them; needs 2 graded weeks. Walk-forward within the season.
- Writes `data/backtests/history_model/learning_{season}.json` and `site/src/data/modelView.json` (upcoming week's side/total picks + confidence). Shown as "Model view" on the Edge Board (`ModelViewPanel.tsx`, leans ≥53%) and in the email (`build_model_view_section`).
- Runs: Wf 4.5 after the feed build (fresh splits each run); Wf 6 Grade on Tuesday refits `build_history_model.py` then the learning layer.
- Oct 21 2026 walk-forward (2026 Wk 1–6, 53%+): sides history-only 22-13 → with layer 23-12; totals 15-12 → 21-11. Tiny samples.

### Season Forecast (futures / win totals, research only)
- `scripts/season_forecast.py [--week N]` — three team-strength views at the cutoff week (WARPS preseason wins, ridge/MAP rating from this season's margins, ridge rating from this season's closing spreads) stacked by a logistic model trained on 2003..S-1 games after the cutoff (leave-one-season-out); then 20k simulations of standings, seeds, playoffs, Super Bowl, best record. Writes `data/backtests/season_forecast_{season}.json`.
- Nov 3 2026 (cutoff Week 8) held-out log loss: all three 0.634 (64.8% winners) vs margin-only 0.639, market-only 0.643, old K=8 Pythagorean blend 0.645, preseason only 0.672. With margin + market in, the preseason prior gets ~0 weight.
- `scripts/season_factor_test.py` (Nov 3 2026, 3,230 held-out games 2003–2025, cutoff Week 8): adding Pythagorean −0.0003 log loss, plain record +0.0005, rest −0.0001, QB-change flag −0.0006 (15/23 seasons), remaining SOS +0.0001, margins capped at ±10/14/17/21 (garbage-time proxy) +0.0018/+0.0006/+0.0001/−0.0002; all together −0.001. None kept: the ridge ratings already adjust for opponents and PF/PA, the simulation plays the real remaining schedule, and blowout margins carry information. QB flag misfires (SEA marked for Darnold returning) — injuries go through `warps_{season}_inseason_adjustments.csv` instead. Referee home-win / home-cover rates don't persist year to year (r = 0.02 / 0.02 over 349 crew-seasons) → noise.
- `scripts/pbp_edge_test.py PBP_DIR` (Nov 3 2026): play-level ratings from nflverse play-by-play (offense/defense EPA per pass and run, garbage time removed at 10–90% win prob, starting-QB EPA per dropback shrunk 100 dropbacks, pace), built only from earlier weeks, walk-forward 2012–2026 from Week 4, graded at the closing line: sides 50.0% (top 10% 49.2%), without QB 49.9%, totals 49.5% (top 10% 52.3%), 4/15 seasons above 52.4%. No edge at the close — public play-level data is already in the closing number. pbp files: `play_by_play_{season}.csv.gz` from the nflverse `pbp` release (~19 MB/season; pyarrow isn't installable here, use the csv.gz).
- Liju's bets: win totals BAL U11.5 $200/$129, NE O9.5 $250/$156, LAC U10.5 $450/$300, DAL U9.5 $500/$416, JAX O9.5 $500/$550, CIN U9.5 $650/$975, ARI O4.5 $700/$875, MIA O4.5 $750/$1,012; futures MIN NFC North −105 $150, MIN NFC +825 $60, MIN SB +2000 $25, JAX AFC +600 $40, JAX SB +1250 $25; MVP Mahomes +850 $20, Murray (MIN) +11000 $10.
- Contests after Week 8: KillerSports ATS 24-7-1, 24.5 pts, 32 of 100 picks used (#1: 45 pts, 73 used); Yahoo straight-up 70-50, 33rd (#1 81-39).

### Model view record and timing (Nov 24 2026)
- `scripts/grade_model_view.py` (Wf 6 Grade, Tuesday; needs full git history) grades the Model view from its committed `modelView.json` snapshots: `late` = last before kickoff, `early` = first of the week, each at its own line. Writes `site/src/data/modelViewRecord.json`; the email "Totals leans" block and the Edge Board panel show it. Sides are shown as coin-flip info only.
- Weeks 7–11 2026: totals 53%+ late 19-11 (63.3%), early 18-8 (69.2%); 55%+ late 8-6, early 7-2; sides 53%+ late 10-6, early 10-5. Early-week numbers graded better → bet Model view totals when they first appear. (A shallow clone hides history before ~Nov 3: `git fetch --unshallow` before grading locally.)

### Betting rules from the 2026 record (Dec 2 2026 review)
- History lean model on every 2026 game at the close (trained 2003–2025): totals **55%+ 14-6 (70%)**, **53%+ 29-16 (64%)**, 51–53% 42-41, <51% 21-30. Live Model view Wk 7–12 early numbers: 55%+ 8-2, 53–55% 11-8, 51–53% 20-18. → **Bet totals at 53%+ only; 2 units at 55%+, 1 unit at 53–55%; nothing below 53%.**
- Weeks 1–6: 53%+ only 8-7 (O/U form inputs need games); Weeks 7–12: 21-9 → **half stakes through Week 6.**
- 53%+ outdoor 20-9 (69%) vs dome 9-7 (56%) → **dome picks one tier lower.**
- Narrative boosters did not hold in 2026 — blind bad-weather Under (rain ≥50% or wind ≥12) 17-17, full-game primetime Under 11-14. Wind is already a model input. **The model number decides; weather/primetime are context only** (period angles are separate and graded at real lines).
- Engine live ledger (`data/historical/live_pick_ledger_2026.csv`, Wk 2–11): 10-5 (totals 6-2, spreads 4-3). Model view sides 53%+ 10-6 early — still info only (2003–2025 sides ≈ break-even).
- Contest: the edge is line value vs where the market moved after the Thursday posting (Wk 12: NE −1 ✅, IND +6.5 ✅, SEA +2.5 ❌ by 3). Early vs game-day numbers graded about the same (65.5% vs 67.6%).
- Breakdown scripts were ad hoc (Model view snapshots from git history + RotoWire weather); rerun after the season with all weeks.
- **Timing (Dec 6 2026, Weeks 7–13):** qualified at the first read 19-10 (66%) vs last read 28-14 (67%); both 17-8; only on game day 11-6; early picks whose line then moved our way 6-2. Betting early is not a problem — it got Week 13's better numbers (WAS@TEN 43.5 → 41.5 close, HOU@PIT 37.5 → 36.5).
- **Sizing / parlay rules after Week 13** (−$350 on the 1pm window: JAX +3 $250 lost by 18 — engine spreads now 4-4; WAS@TEN U and LAC@TB O 53–55% picks at doubled stakes; parlays A/D/E all needed one of those two legs): Model view totals 55%+ = 2u, 53–55% = 1u; engine spread plays ≤1u; **no single bet over 5% of the balance**; parlays ≤1u total, built only from 55%+ legs, no leg in more than two tickets; TD props only as a small side bet, never inside the main parlay.
- **Two-stage card:** Wed/Thu — Model view totals 55%+ full stake, 53–55% half stake; Sunday after the 11:42am run — add games that newly reached 53%+ (only-late qualifiers 11-6, 65%), top up early 53–55% picks still ≥53%, don't add to any that fell below 53%.
- **Under / threshold rules after Week 14 (Dec 16 2026)** — Model view totals 53%+ by direction, last read before kickoff, Weeks 7–14: Overs 19-8 (55%+ 10-4, 53–55% 9-4), Unders 11-8 (55%+ 7-3, **53–55% 4-5**). Week 14 was 10 of 14 games over; both Unders lost (CHI@MIA U39.5 at exactly 55.0% for 2u + a parlay leg, NYG@SEA U39.5). Rules: **Unders at 53–55% = ½ unit (or pass)**; Overs at 53–55% stay 1u; **2u only at 56%+** (a pick at 55.0–55.9% gets 1u); **no parlay leg within 1 point of the 55% cutoff**. Small samples (9 games in the weak bucket) — caution rules, revisit after the season.

- **Confidence bands, Model view totals, last read before kickoff, Weeks 7–16 (Dec 31 2026):** 53%+ overall 39-28 (58%). By band: 52–53% 17-11, 53–54% 12-10, 54–55% 7-3, 55–56% 9-5, **56–58% 6-9**, 58%+ 5-1 — higher confidence above 53% does **not** sort winners (samples of 6–22). By week (53%+): Wk 7–11 17-11, Wk 12–14 14-5, **Wk 15–16 8-12** (half-stakes rule was right). Dome 12-7 vs outdoor 27-21 → the "dome one tier lower" rule isn't holding; treat roof as neutral. Over 26-19 / Under 13-9 at 53%+. **Sizing from Week 17: flat 1u on every 53%+ total; 2u only at 58%+ (tentative, 5-1); Unders 53–55% ½u; no parlay unless both legs 58%+.** Re-check after the season with full data.

### Over/under by week and season (Dec 16 2026, closing totals 2003–2025, regular season)
- Season over rate swings 44.4% (2022) – 55.8% (2010); spread across seasons (SD 3.1 pts) equals pure binomial noise; **year-to-year correlation 0.05** and first-half vs second-half of the same season −0.06 → a high-over season (2026 is 53.8%) doesn't predict more overs. Week-to-week correlation 0.05 (after a ≥65% over week, next week 52.5%, n=40) — no league-wide momentum.
- Week number: overall week profiles correlate 0.18 (odd vs even seasons) / 0.39 (2003–14 vs 2015–25) — mostly noise. Two weeks held in both eras: **Week 1 overs 44.6%** (44.1% / 45.1%) and **Week 11 overs 43.1%** (43.3% / 42.9%) — Under ~55–57%, but 18 weeks were tested, so Week 11 may be chance. Weeks 12–14 47.8% (Under 52.2%, below break-even); Weeks 15–18 ~50%. Weeks 4–5 overs 56.0% in 2003–14 but 50.6% since → gone. Context only, not a bet trigger.
- Monte Carlo (10,000 seasons of coin flips at the real 49.9% over rate, same games): season-to-season spread as wide as the real one 47% of the time (pure noise); some week as low as Week 11's 43.1% 15% of the time (likely chance); two weeks ≤45.3% in **both** eras 3.8%; Week 1 alone 162-201 by chance 3.7% → Week 1 Under is the one week effect that survives. 2026 Model view split: Overs 19-8 vs Unders 11-8 — a gap that big happens 39% of the time if both hit at the pooled 65%; Unders 53–55% at 4-5 happen 17% of the time → the Under rule is cheap caution, not proof.

### Regression and primetime checks (Dec 3 2026, closing lines 2003–2025)
- "Law of averages": team ATS record through Week 8 barely predicts the rest — hot (≥65%) teams 47.8% / 48.5% later (2003–14 / 2015–25), cold 51.2% / 51.6%; fading either is under the 52.4% break-even. Totals revert more: teams over ≥70% through Week 8 go over 46.4% after (47.1% / 46.5% by era) → Under ~53.5% on them; cold-over teams don't flip (50.9%). Already in the history model as O/U form / `under_start`.
- Late-season version (record through Week 12 → Weeks 13–18, 2003–2025): ATS still doesn't revert (70%+ cover teams 46.5% then 52.1% by era; <30% teams 50.3% / 52.3%). Totals: under-heavy teams (≤30% overs, 9+ games) go **over 53.4%** after (54.9% / 52.3%) vs a 47.8% late-season baseline — the `under_start` input; over-heavy (70%+) teams 46.3% overs but only 49.1% in 2015–25. Primetime slot "regression" is inconsistent (MNF over-heavy seasons → 36.7% later overs, n=30; TNF the opposite; SNF none). League-wide season over rate: slope −0.08 — no reversion.
- Every cutoff Week 4–15 (≥65% / ≤35% records, rest of season, 2003–2025): fading hot ATS teams 47.8–51.6% and backing cold ATS teams 49.0–52.0% at every cutoff — **spread regression never pays**. **Under on hot-over teams works from cutoffs Week 7–12: 52.8–54.0%**, above 52.4% in both eras at Weeks 7, 8, 10 and 12; earlier cutoffs too noisy (51.7–52.7%), Week 13+ too few games. Over on cold-over teams ~51% (only Week 15, n=158, clears it). Game level, Weeks 8–17: Under 49.5% with no hot-over team, **54.1% with one, 57.6% with both (n=85)** — overlaps the history model's O/U-form input.
- Primetime (most splits unstable by era — TNF favorites 58% 2003–13 → 47% 2020–25; SNF unders 2020–25 59.6% but overs 52.9% 2014–19). The two that held 2014–2025: **MNF underdogs ~54%** (54.5% / 53.4%) and **MNF unders ~54.5%** (52.9% / 56.0%); MNF divisional unders 57.6% (2010–25, n=99), MNF spread ≤3 dogs 58.1% (n=97), SNF spread ≤3 unders 57.7% (n=111) — small, many slices tested. Context, not standalone bets; 2026 primetime full-game unders were 11-14.

### Public / sharp betting splits (Dec 3 2026, 2026 Wk 1–12 only — no historical splits data)
- Last pregame Action Network splits per game rebuilt from git history of `data/action_all_markets_2026-*.csv` (537 game-markets). Spreads: side with 70%+ of bets 23-29 (fade 55.8%) but 80%+ 12-10, 60%+ 52-56 — no consistent direction; primetime 65%+ public 3-10 (n=13); money − bets ≥5 52-43… ≥10 20-21, ≥15 13-5 — inconsistent by threshold. Totals: public overs 46-44, public unders 23-23, money − bets ≥5 56-46 (54.9%), ≥10 28-25, ≥15 12-13. → no reliable public-fade or sharp-follow edge in one season.
- The learning layer already fits these (`sharp_home`, `sharp_over`): weights −0.002 and +0.031 per SD — near zero. The bigger learned input is line movement (`move_total` +0.087); totals walk-forward 29-16 history-only → 39-17 with the 2026 layer.

### Yahoo pick'em crowd (Dec 3 2026)
- Yahoo's public pick distribution (`football.fantasysports.yahoo.com/pickem/pickdistribution?week=N`, no login; reachable from Actions runners, not from Claude sessions) — straight-up % per team + Yahoo's spread. 2026 Weeks 1–12, 179 graded games: the crowd picked the spread favorite in 165; its team won 67% (favorites overall 69%). By crowd share: 50–65% → 56% wins, 54% ATS; 90%+ → 75% wins, 52% ATS; crowd on the underdog 6-8. Crowd 20+ pts more confident than the spread (n=103): ATS 49-49. → crowd concentration adds nothing against the line; its only use is pool strategy (contrarian picks in close games to separate from ~56 players — `UpsetPicksPanel`).

### Narrow bands, motivation, Yahoo spread/confidence views (Dec 3 2026)
- **1%-wide betting-percentage bins** (2026 Wk 1–12): 1–9 games each. Best-looking bands vs a 2,000-shuffle permutation test: spreads 72–74% of bets 1-8 (public loses) — random outcomes produce a band that extreme 12% of the time; 71–75% 3-12 → 24%; totals' best bands 39–100%. → noise; one season can't support narrow bins (a 3-pt edge needs ~2,000 bets per band). Watch 70–75% spread public going forward as a pre-registered check.
- **Motivation / tanking proxies** (Weeks 13–18, 2003–2025, win% entering the game): bad teams (≤.30) overall 49.8% ATS, as dogs 49.9%, vs other bad teams 50.0% — no tanking edge. **Bad team vs contender (≥.60): bad team covers 46.7% → contender 53.3%** (2003–14 51.7%, 2015–25 55.0%, n=229). Contenders laying 7+ late 52.0%. Final week: top teams (≥.75) as favorites 30-23 (56.6%, n=53; 54.5% / 58.1%); middling teams 47.8%. Proxies only — no true clinch/elimination status computed.
- **Yahoo views** (`pickdistribution?gid=&week=N&type=` blank / `s` / `c` / `sc`): spread view — crowd's ATS side 82-92 (47.1%) at Yahoo's spread, 46.8–48.0% at every share threshold (fade ≈ 53%, one season, Yahoo's own spread); crowd on ATS underdogs 15-19. Straight-up minus spread share on the favorite 30+ pts → favorite covers 18-12 (n=30). Confidence view: higher average confidence wins 68.9% (= favorites). Spread+confidence: higher-confidence side covers 51.2%.

### Angle tracker (Dec 3 2026 — pre-registered, live from Dec 3)
- `scripts/track_angles.py [--fetch-yahoo]` (Wf 3 each run, Wf 6 Grade Tuesday): fixed rules from the Dec 3 research — `contender_vs_bad` (Wk 13+, ≥.60 vs ≤.30, contender ATS), `final_week_top` (≥.75 favored in the last week), `hot_over_under_1/2` (Wk 8+, one/both teams over ≥65% → Under), `mnf_dog`, `mnf_under`, `yahoo_crowd_fade` (fade Yahoo's spread-view crowd at Yahoo's spread), `public_70_75` (fade the spread side with 70–75% of bets). Closing nflverse lines except the Yahoo angle. **Live = kickoff after Dec 3 2026**; earlier 2026 games are in-sample. Promote an angle to a model input only if it's above 52.4% live through the playoffs.
- Keeps `data/yahoo_pickem_{season}.csv` (all four Yahoo views per week; seeded Weeks 1–13 from the Dec 3 pull) and `data/public_splits_{season}.csv` (last pregame Action Network bets/money % per game/market); writes `data/backtests/angle_tracker_{season}.json` (live / in-sample / by-week records + this week's plays). In-sample at launch: Yahoo fade 92-82, hot-over Under (one team) 14-8, MNF dogs 8-4, MNF unders 6-6. Dec 6: added `dog_implied_16_18` (underdog implied points 16–18 → underdog ATS; 2003–2025 53.5%, n=1,071, 54% / 52% by era; 2026 in-sample only 13-22), live from Dec 6 9pm ET via `LIVE_SINCE_BY_ANGLE`. Spread/total ratio and spread×total combos showed nothing stable across eras.

### Quarter / half angles (Nov 27 2026, research — logged and graded, not on the betting card)
- `scripts/period_backtest_extract.py DIR` + `scripts/period_backtest.py DIR` (nflverse pbp 2016–2026 + games.csv): 2,550 games 2017–2026 walk-forward, each period graded vs a line built from the full-game close × that period's earlier-season share (2026: Q1 19%, Q2 30%, Q3 22%, Q4 29%). Unders hit 52–55% at those built lines everywhere (lumpy scoring) — only situational differences count.
- Held in both 2017–21 and 2022–26: **primetime** 1H Under / Q1 Under (Q1 under 10/10 seasons); **spread ≤3** Q3 Under (10/10); **spread ≥7** 1H Over, Q2 Over, Q4 Under; **wind ≥15** 1H Under (−1.3 pts). Cold 2H under and dome 2H over didn't hold. ~0.5–1 pt per period, 52–56%.
- Backup center (Nov 26 2026, 2013–2026 snap counts, 512 games): team ATS 52.3% (dogs 56%, market overreacts), game total under 53.7% (55.1% on the backup's first start). Our injury feeds have no OL — not wired in.
- Backup center, deeper (Dec 3 2026, 2013–2026 snaps + 2016–2026 pbp): the chaos is real — botched snaps ("Aborted" plays) 0.18/game with the regular C, 0.28 with any backup, **0.34 with an inexperienced backup (<3 career C starts)**, 0.38 when that backup replaces a veteran (40+ starts); sacks 2.34 → 2.61/game with a backup. But results match the market: backup-C teams win 247 vs 243 expected from the spread (ATS 52%), inexperienced backups score 0.6 below their implied total, game Under ~54%. Rookie-for-veteran (n=60) splits by favorite/dog and by era with no consistent direction. → priced into sides; only a small total-Under lean. Not wired in (no OL injury feed).
- First real-line grading (Week 12, 12 bets): 8-4 — primetime Q1 Under 2-0, big-favorite Q4 Under 2-0, TEN@JAX 1H/Q2 Over won, NO@CIN 1H/Q2 Over lost (9 first-half points), NE@LAC Q3 Under lost. `data/backtests/*` is gitignored, so `period_angles_*.json` needed a `!` exception (Wf 6 computed it on Dec 2 but couldn't commit it).
- `scripts/log_period_lines.py WEEK` (Wf 3, continue-on-error): real quarter/half lines → `data/period_lines_{season}.csv`; Action Network public scoreboard feed first (shape unverified — on parse failure writes `data/period_lines_debug.json`), else Odds API `totals_h1,totals_q1` event odds (2 credits/game, games within 30h, once per ET day, quota ≥150). Writes this week's angle plays to `data/period_angles_latest.json`.
- `scripts/grade_period_angles.py` (Wf 6 Grade) grades angles at the last logged line before kickoff → `data/backtests/period_angles_{season}.json`.
- **Live record at real lines, Weeks 12–16 (Dec 26 2026, graded from nflverse pbp quarter scores):** close-game (spread ≤3) **Q3 Under 12-5**; big-favorite (7+) **1H Over 9-4, Q2 Over 9-4**; big-favorite Q4 Under 7-6; primetime Q1 Under 6-8, primetime 1H Under 7-7. All periods vs their lines: 1H 44% over (27-34), Q1/Q4 54%, Q2/Q3/2H ~50%. → `log_period_lines.py` no longer lists primetime Q1/1H Under or big-favorite Q4 Under as plays (`RETIRED`; still graded). Keep: close Q3 Under, big-fav 1H/Q2 Over (small stakes, ≤½u).
- **Weeks 15–16 lessons:** Model view totals 53%+ Week 15 7-4, Week 16 0-2 (Christmas Overs) — season 41-22 since Week 7; Weeks 15–16 stay half stakes. Contest lines better than the market went ~7-1 over Weeks 15–16 (GB +3.5 vs market +3, LAR@SEA U40 vs 38.5, ATL@WAS O41.5 vs 43.5, CIN@CAR O55.5 vs 56.5, MIA@GB O42.5 lost) — the best contest picks. Liju's losses came from $150 Overs in Weeks 15–16; keep ½–1u there.

### Pick'em Contest (`scripts/build_top_picks.py` → `site/src/data/topPicks.json`, Contest tab)
- 100 picks/season, ≤10/week, ATS sides + O/U; lines posted Thursday by 2pm MT (4pm ET), picks lock at kickoff; win 1, push 0.5.
- Contest line = `data/contest/contest_lines_{season}_wk{week}.csv` (matchup_key, home_spread, total — entered from what Liju's contest shows; line_source "contest"), else the last snapshot before Thu 4:30pm ET. The contest's numbers can differ from ours (Wk 7 2026: contest CIN −1 vs our snapshot CIN +1.5), so ask for the posted lines each Thursday.

### KillerSports contest automation (Dec 16 2026)
- Secrets `KILLERSPORTS_USER` / `KILLERSPORTS_PASS` (Liju's login; never print). Login form at `killersports.com/contest-nfl/login` (`#username`, `#password`, submit button) → redirects to My Picks.
- `scripts/killersports_contest.py [--week N]` (Playwright, the runner's Chrome): reads `picks?round=week_N` text ("AWAY @ HOME / Spread: HOME ±x / Total: t") → `data/contest/contest_lines_{season}_wk{week}.csv` (only when the week is open; lines post Thu by 2pm MT), and the Standings table → `data/contest/killersports_standings_{season}.json` (our row shown as "(you)", picks left). Runs in **Wf 3 every market update** (continue-on-error, committed) — so Thursday's 4:22pm run builds the Contest card from the real contest lines. **Wf 16** = manual/test run (prints, no commit) and logs the first pickable game's markup.
- Prizes: 1st $1,000, 2nd $500, 3rd 3 months premium. After Week 14: Liju #17, 48.5 pts (48-25-1), 26 picks left; simulated (all players use remaining picks at shrunk win rates) 2nd 13%, 3rd 15%, top-3 28%; main rivals with picks left: brucex77 (28 left), jcckiller (32), NBA Guru (19). Use all remaining picks (~6–7/week) — points are raw wins.
- **Pick submission** (`scripts/killersports_submit.py`, Wf 16 `picks` input, e.g. `SF@LAC:ou:over,BAL@PIT:ats:home`): each pick is a plain form on the game card (POST `/contest-nfl/picks/submit`, hidden `game_id` / `pick_type` ats|ou / `pick_value` away|home|over|under); a chosen button gets class `pick-btn selected` (and a `pick-btn-delete` button appears — clicking a selected pick again may clear it, so already-selected picks are skipped). Verifies by the selected class + the season counter going up by the number of clicks. **Only dispatch with picks Liju confirmed in chat.** First run Dec 17 2026: Week 15, 8 Overs, 74 → 82, all confirmed.
- Wf 4.5 builds the Model view **before** the Contest card (`build_top_picks.py` reads `modelView.json`; until Dec 17 it ran first and used the previous run's numbers). The card's "picks used" comes from the KillerSports standings JSON (`picks_used` in topPicks.json), typed value only as a fallback; ties in expected value are ordered by the game's Model view number (`model_conf`).

### Straight-up pool (Liju: ~56 players, weekly winner + season winner; was 59-47 vs leader 70-36 after Week 7)
- After Week 14 (Dec 16 2026): Liju 127 pts (≈127-80), 32nd; leader 140-67. Catching 13 wins in Weeks 15–18 ≈ 0% even with 24 contrarian picks (simulated) → weekly-prize mode (5–6 upsets/week, ~4.5% per week, ~17% to win at least one of the last 4). Close-game underdogs 2026: 39-58.
- Vegas favorite SU 2026 Wk 1–7: 68-38; site recommendation (WARPS Wk 1–5, favorite Wk 6+) ≈ 67-39.
- `UpsetPicksPanel.tsx` (Pick'em Games tab): up to 6 closest open games (favorite ≤ 3.5) with the underdog, Model view agreement (≥52%), and the last game's total as tiebreaker. Simulated weekly-win odds for 56 players: all favorites 0.2%, 5–6 upsets ~4.5% (even share 1.8%).

### Line sanity (Action Network halves can carry an alternate line, e.g. NE@MIA '+16.5 | +6.5' when NE was −7)
- `nfl_common.home_spread_from_line(line, moneyline)` resolves halves that disagree by >1 pt (moneyline favorite, else the smaller number); `spread_line_for_side` keeps halves within a point as quoted (contract check). Site `lineForSide` mirrors this.
- **Scrape corrections, layered so the Odds API is the last resort** (`scripts/verify_scraped_lines.py WEEK`, Wf 2 and Wf 3 right after the Action Network scrape; rewrites the scrape CSV in place so engine/feed/contest/site/email all use the fixed number):
  1. the scrape itself: a bad spread is one real half + an alternate, so the real half is usually there;
  2. free references pick the half / confirm the line: nflverse consensus + Wf 11's morning `data/current_odds_api.json` (≤30h);
  3. our cached paid call `data/odds_api_cache.json` (≤3h, committed);
  4. a live Odds API call only for unsettled games, only the markets needed (1 credit each), not within 30 min of the last call or when quota < 60 (read from the `x-requests-remaining` header);
  5. else the free reference value. Moneylines have no free source, so a bad one needs 2–4.
  Checks: spread halves within 1 pt and ≤2.5 off reference; over/under match and ≤3 off; moneyline implied sum 0.97–1.15 with the same favorite as the spread. Log `data/line_corrections_{season}.csv`; latest `data/line_verify_latest.json`. Nov 1 2026: 5 of 13 spreads had a bad half, all fixed from the scrape with 0 credits.
- `canonical_team('LA')` returns LAR (nflverse writes the Rams as LA; the substring match used to read it as ATL).
- `scripts/check_lines.py` (Wf 4.5 after the feed build) compares each unplayed game's spread/total with nflverse's consensus; gaps > 2.5 (spread) / 3 (total) go to `site/src/data/lineCheck.json` along with the scrape corrections and data warnings (stale scrape > 8h, scheduled game missing or duplicated, total outside 30–65) → Edge Board `LineCheckBanner` + email "Line check" box. `detect_line_moves.py` drops moves nflverse doesn't confirm and skips started games.

### Action Network source (Dec 1 2026)
- **Primary: `scrapers/action_network_public_feed.py WEEK`** (Wf 2 and Wf 3 scrape step) — Action Network's no-login `api.actionnetwork.com/web/v2/scoreboard/nfl` feed (`periods=event`), filtered to the week's nflverse schedule. Each market's line = most-quoted across books, prices = median at that line; bets %/money % from the consensus book 15 (`bet_info.tickets/money.percent`; 0/0 = no splits). Writes `data/action_all_markets_<date>_.csv` in the page-scrape format **only when every unplayed game has spread, total and moneyline with splits**; otherwise exits 1 and writes nothing. `Num Bets` is blank (nothing reads it). Probe Dec 1: Week 13, 14/14 games complete.
- **Backup: `scrapers/action_network_scraper_cookies.py`** (cookie login → email/password, one retry after 20s). Runs only if the feed fails or is incomplete; if both fail the step fails — no partial data. `ACTION_NETWORK_COOKIES` expired ~Nov 29 and the password login is intermittently rejected as a bot (Wf 3 failed Nov 29 6:57pm, Dec 1 5:28am and 3:52pm), so the feed is what keeps runs alive.

### Stale week folders (data/week{N}/ is not split by season)
- `data/week{N}/` and `data/historical/week{N}_master.*` are reused every season, so they can hold last season's files or an old dry run (Week 10 2026: an Aug 12 dry-run `final.json` with another schedule's 14 games, plus a stray `WSH@NYG` row — 29 rows on the site; weeks 16–18 still hold 2025 masters).
- `build_week_master_table.py` (Nov 12 2026): ignores a stage whose `metadata.json` timestamp is > 10 days older than the newest stage or that `metadata.json` doesn't list, starts fresh when the existing master is from another season, and drops existing rows not on this week's ESPN schedule.
- Nov 12 2026 cleanup: `archive_season.py --season 2026 --apply` moved 2025's Weeks 11–18 and playoff folders/masters and the Aug 12 Week 10 dry-run `final*` files to `data/archive/before_2026/` (209 files).

### Known Deferred Gap
- **Wf 11 doesn't rebuild engine feed**: After Wf 11's daily Odds API refresh, `warpsMarketOverlay.json` has fresh prices but `matrix_engine_feed.json` is stale until Wf 4.5 next runs. Deferred — engine feed needs master JSON context that Wf 11 doesn't run. The window is at most one day since Wf 4.5 runs multiple times weekly.

## Git Workflow
- After each PR merges to main, reset the dev branch:
  ```
  git fetch origin main
  git checkout -B claude/warps-nfl-empirical-run-p2Nbd origin/main
  git push --force-with-lease
  ```
- Push: `git push -u origin claude/warps-nfl-empirical-run-p2Nbd`
- Always create a PR after pushing; check for `.github/pull_request_template.md` first
- PRs subscribed via `mcp__Claude_Code_Remote__subscribe_pr_activity`

## Supabase
- Publishable key `sb_publishable_Fh_OJIdc1gVT9BYjv8Ud9A_mWmQTbKx` — safe for client-side use (RLS enforced)
- Never log `GMAIL_USERNAME` or `GMAIL_APP_PASSWORD`

## Active PRs
_None as of 2026-09-18_
