---
feature: fix_580_style_sync_conflicts
status: completed
created: 2026-12-24
chunk_size: adaptive
total_tasks: 3
estimated_lines: 200
---

# Style dirty flag race during sync: Tasks

## Overview
Implements `design.md`: the style sync task watches `styleChanged` on its layers
while it holds the sync lock, and completion clears `rana/style_dirty` only
for layers that did not change. No new layer metadata.

## Task List

### Foundation

#### Task 1: Style-change watching on the task
- **Estimate:** ~50 lines
- **Files:** `rana_qgis_plugin/workers/styling.py`, `rana_qgis_plugin/loader.py`,
  `tests/workers/test_styling.py`
- **Description:** Add `StyleUploadTask.style_changed_ids: set[str]`. Add a
  small Loader helper that, given a task and layers, connects `styleChanged` to
  add the layer id (not the layer) to the set, and returns/stores a way to
  disconnect. Add a helper that clears the style dirty flag for a list of
  layers except those in `style_changed_ids`.
- **Depends on:** None
- **Acceptance:** Changing a watched layer's style adds its id; after
  disconnect it no longer does; the clear helper skips changed layers and
  tolerates removed layers.
- **Evidence:** New unit tests with real `QgsVectorLayer`s pass.

### Core Implementation

#### Task 2: File style path
- **Estimate:** ~70 lines
- **Files:** `rana_qgis_plugin/loader.py`, `tests/loader/test_upload.py`
- **Description:** In `upload_styles`, start watching `layers_for_keys(keys)`
  right after `acquire_sync_keys` succeeds. Stop watching on every path that
  releases the keys (early returns, `taskCompleted`, `taskTerminated`). In
  `handle_sync_completed` style branch use the filtered clear from Task 1.
- **Depends on:** Task 1
- **Acceptance:** A style change after the lock and before completion leaves
  the layer dirty; no change clears it; a failed task leaves it dirty;
  handlers are disconnected afterwards.
- **Evidence:** Unit tests pass for those four cases; existing upload tests
  still pass.

#### Task 3: Publication style path
- **Estimate:** ~80 lines
- **Files:** `rana_qgis_plugin/loader.py`,
  `tests/layer_management/test_publication_style_items.py` (or `tests/loader/`)
- **Description:** In `start_publication_style_sync`, start watching the layers
  matching the publication and `node_paths` after `acquire_sync_keys`.
  Extract the matching loop from `post_publication_version` into one helper used
  for watching and clearing. Use the filtered clear there. Stop watching on all
  exits (including the `finally` of `handle_publication_sync_completed` and the
  terminated handler).
- **Depends on:** Task 1
- **Acceptance:** Same four cases as Task 2 for a publication layer, including
  the changed layer staying dirty after the version is posted.
- **Evidence:** Unit tests pass; existing publication style tests still pass.

## Notes
- Tasks 2 and 3 are independent of each other [P] but both edit `loader.py`;
  do them sequentially to avoid conflicts.
- Pre-commit hooks and unit tests must pass per commit. E2E runs in CI.
- Manual UI paths: edit style in the Layer Styling panel while (a) a file group
  style sync and (b) a publication style sync runs (also with the Overwrite
  prompt); badge must remain. Also check sync-from-close.
- Deferred: per-file clearing on partial failure; queueing close-sync behind a
  running sync (see design "Out of scope").

## Progress
- [x] Task 1: Style-change watching on the task
- [x] Task 2: File style path
- [x] Task 3: Publication style path
