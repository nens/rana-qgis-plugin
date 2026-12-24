---
type: decision
id: 20261224-1000-publication-auto-refresh-scope-opened-only
date: 2026-12-24
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
tags: [publications, refresh, focus, ux]
participants: [engineer, build agent]
---

# Auto-refresh stays enabled for publications with nothing open

Date: 2026-12-24
Issue: nens/rana-qgis-plugin#578
Builds on: 20261130-1600-publication-refresh-scope.md

## Context
Focus-regain cascades from `RanaPublicationsDataItem` through every populated
publication; `RanaPublicationDataItem.equal()`/`is_stale_against()` silently
replace (collapse) any item whose `built_version` is behind the fetched
`latest_version`. This risks diverging the layer panel from the browser tree
when the publication's layers are open: the browser's built state no longer
matches what the user sees opened, with no warning.

## Decision
Auto-rebuild on focus-regain keeps running unchanged for publications with
nothing open: the browser item is still freely replaced/rebuilt when stale,
since there is no opened state that can diverge. It is newly withheld only
for publications that currently have opened layers
(`find_publication_root_groups()` non-empty) — today's cascade silently
replaces/collapses those too, which is the actual bug this issue is about.

## Consequences
- `is_stale_against`/`equal` gain a check against open groups; when open, the
  item is kept (not replaced) regardless of version mismatch, and instead
  flagged for the visual marker (separate decision).
- Manual refresh remains the only way to update a publication that has
  opened layers, per the confirm/close flow (separate decision).
