---
type: decision
id: 20261224-1100-publication-refresh-blocked-when-unsynced
date: 2026-12-24
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
tags: [publications, refresh, sync-prompt, ux]
participants: [engineer, build agent]
---

# Refreshing a publication with unsynced layers is blocked

Date: 2026-12-24
Issue: nens/rana-qgis-plugin#578
Builds on: 20261224-1030-publication-manual-refresh-confirm-close.md,
20261222-1400-reopen-changed-file-block-or-confirm.md

## Context
Manual refresh of an outdated publication closes its open layers. Earlier
drafts let the normal layer-removal sync prompt handle unsynced layers. But a
publication style sync always builds on the latest version: syncing layers
opened at v3 while v4 exists hits `confirm_publication_overwrite`, and an
overwrite creates v5 right after the Browser was rebuilt at v4. Opening a
changed file already solves the same problem by blocking
(`20261222-1400`).

## Decision
A publication whose open layers have unsynced data or style changes
(`Loader.unsynced_layer_names`) is never closed by a manual refresh. It is
skipped, and its unsynced layers are named in a bar warning; in a batch, all
blocked publications are reported in one warning. The user syncs or discards
first, then refreshes again. This applies even when the publication is
outdated; Refresh stays enabled (it is only disabled when up to date,
`20261224-1050`).

## Consequences
- Closing a publication during refresh never triggers a sync prompt or a
  version conflict; no dependency on `LayerRemovalSyncPrompt` batching.
- Consistent with reopening changed files.
- Refresh can be enabled yet only show a warning for a dirty, outdated
  publication. Acceptable; same as reopening.

## Updates

- 2026-12-24: only an outdated publication can be blocked. The version is
  checked first; an up-to-date open publication with unsynced changes is
  reported as up to date and never triggers the warning, since nothing would
  be closed. This matters because root and "Publications" refresh run the
  check on every open publication.
