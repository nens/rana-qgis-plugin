---
type: decision
id: 20261222-1130-reopen-check-covers-whole-file
date: 2026-12-22
status: superseded
supersedes: null
superseded_by: 20261222-1400-reopen-changed-file-block-or-confirm
impacts:
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/layer_management/close_sync_prompt.py
tags: [reopen, sync-prompt, file-ref]
participants: [engineer, build agent]
---

# Re-open check covers every open layer of the downloaded file

Date: 2026-12-22
Issue: nens/rana-qgis-plugin#597
Builds on: 20261222-1100-reopen-modified-layers-two-dialogs.md

## Context
`BaseDownloader.download_url` overwrites the local GeoPackage in place. Opening
layer `bar` of `vector.gpkg` while `foo` has edits overwrites foo's edits on
disk without any prompt, because only same-name/same-source layers are replaced.
Checking only the layers that will be re-opened would leave this unprotected.

## Decision
Before downloading a file, the dirty check covers every layer in the project
that comes from that file (data or style unsynced), not just the layers being
re-opened.
- Continue: those layers are removed before the download, so the SyncDialog
  covers all of them.
- Skip modified: the download/open for that file is skipped.
- Cancel: abort the whole open request.

## Consequences
- Opening bar can now close foo (with a warning). Intended: the file is replaced.
- "Skip" is per file, not per layer.
