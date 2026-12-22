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

Small NS event files keep their original layout. Captures contain a `changes` array, and the derived `site/data/lifecycle/ns-changes.json.gz` and `site/data/ns-days/*.json.gz` contain arrays directly. A larger file is an index with `count` and an ordered `parts` list. The index retains any capture metadata. Read each part as a gzip-compressed JSON array from the sibling directory with the same basename and the `.parts` suffix. Concatenate the arrays in index order to recover all `count` events.

Python tests: `python3 -m unittest discover -s scripts/tests -v`. The analyzer requires full history (`fetch-depth: 0`). No credentials or personal registrant data are stored.

## Open-data aggregation and older observations (v3)

The observatory combines distinct data families without pretending they measure the same population:

- Published registry stock from November 1999, DNSSEC counts/share from March 2010 and the available a.nic.ch/b.nic.ch query series.
- Published monthly Top 1000 files from July 2017. The measurement changed from resolver counts to autonomous-system counts in February 2019; the source also reports partial double-counting in that month. Ranking membership is not registration status or website traffic.
- All currently linked Health Reports, preserved as raw JSONL.GZ plus SHA-256 provenance, aggregates, daily probes and a current per-name index. DOMAIN-DNSSEC individual rows contain failures; population denominators come from the FOOTER. A missing row is not an individual successful test.
- Public aggregate charts for TLD market share, holder types/countries and dispute resolution. Page retrieval date is kept separate from observation dates; no individual holder data is collected.
- Earlier daily .ch observations from https://github.com/antoinet/chzone, pinned through 25 January 2026, with a canonical baseline on 2 January 2021. They fill older history and gaps. Existing fork observations take precedence on overlapping UTC dates. Cross-source endpoint differences have explicit provenance and are excluded from daily statements. The frozen event archive is endpoint-validated against the source; no gigantic upstream Git repository is committed here.

`python3 scripts/sync-switch.py` archives available official files, catalogs missing downloads and emits browser-sized indexes. `python3 scripts/bootstrap-history.py` creates the historical archive once using a compiled linear sorted-file comparator. `python3 scripts/build-observatory.py` replays the merged canonical timeline, stores original and quality-filtered cumulative counts and publishes bounded monthly return chunks. The first baseline is not counted as new registrations. Before the earliest snapshot, individual cycles remain unknown; the official stock series is not a substitute for a complete domain list.

The daily AXFR parser now preserves NS, child DS, available in-zone A/AAAA glue, SOA, before/after deltas and a SHA-256 of the received transfer. Full RRSIG/NSEC3 raw histories are not retained. Normalized technical records begin with the first successful new capture; historical values are not invented.

The daily and on-change workflows use full Git history, run parser/history/import tests, maintain the official-source archive and rebuild derived observations. First bootstrap may take longer; subsequent runs reuse the committed frozen archive. The public source-use restrictions are documented at https://portal.switch.ch/pub/open-data/.

The second-level .ch domain lists for 12–21 December 2026 were recovered from `antoinet/chzone`. `archive/zone-history/recovered-snapshots.json` records the source commits, capture times, SOA serials and domain counts. The source changes on 12 and 22 December are labelled in the published history. The recovered lists carry domain names only. The original nameserver, DNSSEC and glue observations for those ten days are unavailable.
