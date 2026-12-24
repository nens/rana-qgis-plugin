---
feature: fix_580_style_sync_conflicts
status: completed
created: 2026-12-24
decisions: []
---

# Style dirty flag race during sync (fix_580_style_sync_conflicts)

## Overview

Data layers are locked during sync, but styles cannot be locked. Since
8a9a87c all style uploads go through a snapshot (`capture_layer_styles`), so
the upload itself always sends a consistent style. The remaining problem: a
style edit made *after* the snapshot and *before* completion is wrongly
cleaned, because completion clears `rana/style_dirty` unconditionally
(`loader.py` `handle_sync_completed` for files, `post_publication_version`
for publications). The edit is then hidden from the badge and the close prompt.

Fix: the sync task itself records which captured layers had a style change
while it held the sync lock, and completion clears the dirty flag only for the
others. No new layer metadata.

## Decisions and rejected alternatives

1. **Track changes on the task, not the layer** (chosen). `rana/style_dirty`
   stays the only style flag. Rejected:
   - *Clear flag at snapshot, re-set on failure*: the snapshot is taken before
     the dialog, lock, target verification and conflict prompt, so every
     failure/cancel path would need to re-set the flag. Missing one loses a
     dirty state. Also shows the layer as clean (badge, close prompt, saved
     project) while the upload runs.
   - *Revision counter / synced-revision properties*: correct, but adds layer
     metadata. Rejected to keep metadata minimal.
   - *Reset a `style_changed` bool at capture*: the close-sync path captures
     layers that stay in the project (layer-tree move, partial group removal;
     `close_sync_prompt.py` `queue_prompt_for_layer_ids` /
     `_flush_pending_prompt`, and `capture_style_items` snapshots all layers
     of a file). Such a capture could reset the bool during a running
     on-demand sync, hiding an edit. Resetting only after the lock is
     acquired avoids this, and the task-local set achieves that without
     shared state.
2. **Start watching after `acquire_sync_keys` succeeds**, not at capture.
   Captures that never upload then need no cleanup. This relies on no style
   edits between snapshot and lock: the sync dialog and conflict prompt are
   modal. See open question 1.
3. **dirty + dirty = dirty**: a style change during upload leaves the existing
   `styleChanged` handler's `True` in place; completion simply does not clear
   it. A failed upload never clears anything.

## Design

### Watching
In `Loader.upload_styles` and `Loader.start_publication_style_sync`, right
after the sync keys are acquired, for every layer covered by the task:
- connect `layer.styleChanged` to a handler that adds the **layer id** (not
  the layer object) to `task.style_changed_ids: set[str]`.
- keep the connections so they can be disconnected.

Disconnect on both `taskCompleted` and `taskTerminated`, next to the existing
`release_sync_keys` handling, and on the early-return paths that release the
keys.

### Covered layers
- File styles: layers returned by `layers_for_keys(task.rana_sync_keys)`, i.e.
  exactly the layers the completion handler clears today.
- Publication styles: the layers whose `RanaPublicationLayerRef` matches the
  publication and one of `context.node_paths`, i.e. the layers
  `post_publication_version` clears today. Extract the existing loop into one
  helper used for both watching and clearing.

### Clearing
- `handle_sync_completed` (style branch) and `post_publication_version`:
  skip `clear_dirty(layer, STYLE_DIRTY_PROPERTY)` for layers whose id is in
  `task.style_changed_ids`, and for layers that were not watched
  (`task.style_watched_ids`). The completion lookup can return layers opened
  mid-sync; their edits were never observed, so they stay dirty. Data and
  raster-baseline branches are unchanged.
- Failure/termination paths: unchanged (flag never cleared).

### Components touched
- `rana_qgis_plugin/loader.py`: watch/unwatch, clear filtering.
- `rana_qgis_plugin/workers/styling.py`: `StyleUploadTask.style_changed_ids`
  attribute (plain set; the task runs on a worker thread but the set is only
  mutated from the main thread and read on the main thread at completion).
- No change to `layer_dirty_flags.py`, no new custom properties.

## Tests (unit, real layers, no mocks)
- Style change during a running task: layer stays dirty after completion.
- No change: flag cleared.
- Failed task: flag stays.
- Change before the keys are acquired (not tracked) is covered by the modal
  assumption, not tested.
- Layer removed before completion: no error.
- Handlers are disconnected after completion/termination (a later style change
  does not touch the finished task's set).

Manual UI paths: edit the style in the Layer Styling panel while a style sync
of (a) a file group, (b) a publication runs, including the Overwrite conflict
prompt; the badge must remain after the sync. Also sync-from-close.

## Out of scope
- Data dirty state (layers are locked during sync).
- **Follow-up (separate spec):** a close-prompt style upload for a file whose
  sync is already running fails with "A sync is already in progress", and since
  the layers are removed those changes are lost silently. Queue the close sync
  until running syncs finish.

- **Partial failure of a multi-file style sync:** today one task covers all
  selected files, and one failed file leaves every file dirty (all-or-nothing).
  Over-cautious but nothing is hidden, so it is unrelated to this fix. The
  `style_changed_ids` filter works the same with per-file clearing, should that
  be done later. Publications are separate tasks and stay all-or-nothing.

## Resolved Questions
1. ~~Do the blocking network calls between snapshot and lock let user input
   through?~~ Resolved: they are not between snapshot and lock. In
   `upload_styles` the order is capture (menu) -> dialog (modal) ->
   `acquire_sync_keys` -> `verify_style_target` (network) ->
   `prepare_style_items`; `start_publication_style_sync` likewise acquires
   the key before `build_publication_style_task` (network + prepare). So
   watching started right after the lock also covers the network calls. The
   only pre-lock window is the modal dialog. For completeness: the network
   calls use `NetworkManager` (`network_manager.py:235-273`), which waits in a
   nested `QEventLoop` with `ExcludeUserInputEvents`, so user edits are
   blocked there anyway. `simple_fetch` (used by
   `get_publication_version_details`) was not inspected; irrelevant given the
   ordering above.
