---
type: decision
id: 20261222-1100-reopen-modified-layers-two-dialogs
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

# Re-opening modified layers: pre-download dialog, then sync prompt

Date: 2026-12-22
Issue: nens/rana-qgis-plugin#597

## Context
Re-opening a layer replaces the existing one via `add_layer_to_group`
(`project.removeMapLayer`). `LayerRemovalSyncPrompt` then shows the sync dialog
after the download, unexpectedly and with no way to cancel the open.

## Decision
Two dialogs, in the main thread and modal:
1. Before the download starts: if layers that would be replaced are modified,
   ask Cancel / Skip modified / Continue.
2. On Continue, remove those layers before the download, so the existing
   `SyncDialog` (via `LayerRemovalSyncPrompt`) runs up front and nothing is
   removed mid-download.

## Consequences
- The new UI is one three-way dialog. The sync prompt is reused as is.
- The user may see two dialogs when continuing.
