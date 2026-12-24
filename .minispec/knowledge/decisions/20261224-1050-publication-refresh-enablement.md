---
type: decision
id: 20261224-1050-publication-refresh-enablement
date: 2026-12-24
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
tags: [publications, refresh, ux]
participants: [engineer, build agent]
---

# Disable Refresh only with confident "no update" evidence; no new polling

Date: 2026-12-24
Issue: nens/rana-qgis-plugin#578
Builds on: 20261224-1010-publication-update-marker.md,
20261224-1020-no-publication-polling.md

## Context
The issue's related point asks whether the Refresh action should always be
disabled unless a new version is actually known to exist, to avoid
pointless manual refreshes. This must not require new background fetches
(no polling, per `20261224-1020`).

## Decision
`RanaPublicationDataItem.actions()` disables the REFRESH action only when
there is confident evidence of no update: `latest_version` was fetched (not
`None`) and equals the version stamped on every open layer of the
publication (`20261217-1000`). Any unknown case (no fetch yet, publication never opened,
fetch failed) leaves REFRESH enabled, mirroring the existing conservative
"don't assume stale on unknown" rule already used in `is_stale_against()`
(`publication_items.py:559-570`).

## Consequences
- Reuses the `latest_version` already fetched for the marker
  (`20261224-1010`); no new requests.
- A freshly started QGIS session (before any focus-regain fetch) always
  shows REFRESH enabled, since nothing is known yet.
