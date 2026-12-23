---
type: decision
id: 20261222-1400-reopen-changed-file-block-or-confirm
date: 2026-12-22
status: accepted
supersedes:
  - 20261222-1100-reopen-modified-layers-two-dialogs
  - 20261222-1130-reopen-check-covers-whole-file
superseded_by: null
impacts:
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/layer_management/close_sync_prompt.py
tags: [reopen, sync-prompt, file-ref]
participants: [engineer, build agent]
---

# Opening a changed file: block when unsynced, otherwise confirm reloading its open layers

Date: 2026-12-22
Issue: nens/rana-qgis-plugin#597
Builds on: 20261222-1200-version-check-then-dialog-two-phases.md

## Context
A download overwrites the local GeoPackage, which is shared by every open
layer of that file. Unsynced edits in any of them (not only the layer being
opened) are lost or trigger the layer-removal sync prompt mid-open.
Superseded designs tried to sync or remove layers before the download; that
needs waiting on async sync prompts and upload tasks, plus handling a declined
sync. Too much for a bugfix; UX will revisit the interaction later.

A download is only needed when the server version differs from the version
stamped on the file's open layers (or a layer has no stamp). With the same
version the file is opened from the local copy (phase 1), so dirty layers are
not at risk and nothing is blocked: opening another layer of an edited file
must keep working.

## Decision
Per file in an open request, when a download is needed and layers of that file
are open:
- Any open layer of the file has unsynced data or style: **block**. The file is
  skipped and the dirty layers are named. The user syncs or discards first.
- Otherwise: **confirm**. Reload re-opens all open layers of the file at the
  new version together with the requested layers; Cancel aborts the request.

Batch opens (`open_in_qgis`) classify all files first, report all blocked files
in one bar warning and show at most one confirm dialog listing every file to be
reloaded and its affected layers. Cancel aborts the whole request, like the
existing "download N files?" question.

Same version: the file opens from the local copy and an already-open layer is
kept. If a layer the request would (re)open is already open and has unsynced
changes, the file is blocked too, with the same warning: a layer with unsynced
changes is never silently kept and never replaced. Only the requested layers
count here (a dirty `foo` does not block opening `bar`); for a whole-file
request all open layers of the file count.

## Consequences
- No sync or removal is started by opening; no async orchestration.
- Opening foo can reload bar, but only after the user confirms a dialog that
  names bar. All open layers of a file stay at one version.
- The user has no simple way to discard changes besides closing the layer
  without syncing; revisit with UX.
- Users must sync or discard by hand before opening a newer version of a file
  they edited.
- Layers opened before this feature have no stamp and count as changed once.
