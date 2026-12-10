# .ch domains

This project queries and tracks .ch domains. Updated daily using github action.

Stats: [./ch-summary.txt](./ch-summary.txt) \
Domains: [./ch/](./ch/)

## Dashboard

A static dashboard in [./site/](./site/) visualises daily registrations &
deregistrations with a draggable timeline. It reads precomputed JSON from
`site/data/` (no backend).

Per-day stats are derived from git history: because each daily snapshot is
sorted, `git diff <prevDay>..<day>` over `ch/` gives added lines
(registrations) and removed lines (deregistrations).

Build the stats:

```
node scripts/build-stats.mjs --all   # backfill entire history (full clone)
node scripts/build-stats.mjs         # incremental: only the newest day
```

The dashboard stats workflow runs the incremental build after snapshot updates.

### GitHub Actions

- `daily.yml`: updates `ch/` and `ch-summary.txt` from the daily query.
- `dashboard-stats.yml`: builds `site/data/*` from git history via `scripts/build-stats.mjs`.
- `pages.yml`: deploys the static dashboard from `site/` to GitHub Pages.

### GitHub Pages

After enabling Pages in repository settings (source: GitHub Actions), each push
to `main` that changes `site/**` triggers deployment.

Serve locally:

```
npx serve site            # or: (cd site && python3 -m http.server)
```

## Run Manually 

```
./query.sh
```

## Observatory v2: returns, data quality and nameservers

`scripts/build-observatory.py` replays the complete Git history, selects the last snapshot of each UTC date and normalizes second-level .ch names. Existing names in the first snapshot form a baseline, not new registrations. It publishes daily first observations, return events, compressed per-domain indexes, cohort statistics and cumulative observed counts. Counts and durations refer to zone observations; hidden cycles between captures cannot be recovered.

Quality has two independent dimensions: acquisition intervals (calendar gaps, capture spacing outside 18–30 hours, first recovery comparison) and statistical screening (same-weekday local median/MAD, ±56 days, fallback ±28 days; modified score >3.5 and absolute deviation >max(500, 50% of the local median)). A suspected outlier is not a confirmed failure. Original events remain unchanged. The Site defaults to comparable intervals excluding suspects; the sensitivity switch includes suspects but never treats multi-day intervals as daily data. Date-specific reviewed decisions may be recorded in scripts/quality-overrides.json. No linear imputation is used for records or weekday statements.

Return-duration summaries include only comparable closed episodes. 7/30/90-day rates use sufficiently aged departure cohorts with comparable follow-up; open absences are not zero-duration returns. Duration bounds reflect the last present, first absent, last absent and first returned snapshots. Cumulative first observations exclude the initial baseline and include labeled observations at uncertain intervals as lower-bound observed counts.

`query.sh` now validates a complete AXFR via `capture-zone.py` and stores normalized NS sets in `ns/current/<sha256-prefix>.json.gz`, metadata/SOA serial in `ns/latest.json`, and immutable before/after deltas in `ns/events/`. The first capture is a baseline; historical NS values are unknown, never inferred from today's nameservers. Reordering NS entries does not produce a change. Transfers without an SOA, under 2 million delegations, or with a drop over 5% abort before replacing the snapshot. Daily capture runs at 01:35 UTC; it builds and pushes derived data in the same workflow because token-authored pushes do not trigger other workflows.

Python tests: `python3 -m unittest discover -s scripts/tests -v`. The analyzer requires full history (`fetch-depth: 0`). No credentials or personal registrant data are stored.
