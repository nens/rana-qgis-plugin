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

# Refresh stays enabled; classify when triggered; no new polling

Date: 2026-12-24
Issue: nens/rana-qgis-plugin#578
Builds on: 20261224-1010-publication-update-marker.md,
20261224-1020-no-publication-polling.md

## Context
The issue's related point asks whether the Refresh action should always be
disabled unless a new version is actually known to exist, to avoid
pointless manual refreshes. This must not require new background fetches
(no polling, per `20261224-1020`).

## Options Considered
- Disable Refresh when `latest_version` is known and equals the stamp on every
  open layer: rejected during implementation. The menu state then depends on
  when `latest_version` was last fetched, and the user gets no feedback on why
  the action is greyed out.
- **Always enabled, classify on trigger** (chosen).

## Decision
`RanaPublicationDataItem.actions()` keeps REFRESH enabled. Triggering it runs
`confirm_and_refresh_stale_publications()`, which classifies the publication:
- not open: rebuilt;
- open and up to date (or `latest_version` unknown): no-op with an
  "already up to date" message;
- open with unsynced layers: warning, nothing closed (`20261224-1100`);
- open and outdated: confirm and close (`20261224-1030`).

## Consequences
- No new requests; reuses the `latest_version` fetched for the marker
  (`20261224-1010`).
- A user who refreshes an up-to-date open publication gets an explicit
  message instead of a disabled action.

## Updates

- 2026-12-24: the original decision (disable Refresh with confident "no
  update" evidence) was replaced during implementation, approved by the user.
  The Decision section above describes the current behavior.
