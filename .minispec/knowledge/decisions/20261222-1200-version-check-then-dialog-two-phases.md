---
type: decision
id: 20261222-1200-version-check-then-dialog-two-phases
date: 2026-12-22
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/layer_management/layer_manager.py
  - rana_qgis_plugin/utils/api.py
tags: [reopen, sync-prompt, file-ref]
participants: [engineer, build agent]
---

# Fix #597 in two phases: version check first, dialog second

Date: 2026-12-22
Issue: nens/rana-qgis-plugin#597
Phase 2 detailed in: 20261222-1400-reopen-changed-file-block-or-confirm.md

## Context
Opening a layer always downloads the file over the local GeoPackage. If the
server version equals the stored local version, nothing needs to be replaced.
The server versions files with a revision `ref`. `last_modified` is a
timestamp, not a version identifier (it stays in use only for upload conflict
detection, unchanged). The latest ref comes from the file history endpoint
(`.../files/history?limit=1`); file details for that version from
`.../files/stat?ref=<ref>`.

## Decision
- Opening: fetch the latest ref (history, limit=1), then the file details for
  that ref. The file item carries the ref into the downloader, and the ref is
  stored on the opened layers (`rana/file_ref` custom property).
- Phase 1: compare the layer's stored ref with the latest history ref. Equal: open
  from the local copy, no download, no removal; an already-open layer with the
  same name and source is left in place.
- Phase 2: when versions differ (or a layer has no stored ref) and layers of
  the file are open: block if any is dirty, otherwise confirm reloading all of
  them (see 20261222-1400).

## Consequences
- Phase 1 removes most cases phase 2 would have had to handle.
- After phase 1 alone, the bug remains for files whose server version changed.
