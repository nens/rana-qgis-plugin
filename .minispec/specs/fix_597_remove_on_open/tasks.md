---
feature: fix_597_remove_on_open
status: planned
created: 2026-12-22
chunk_size: adaptive
total_tasks: 7
estimated_lines: 420
---

# Re-opening a dirty layer prompts sync (#597) Tasks

## Overview
Phase 1 skips the download when the local copy is current. Phase 2 blocks
changed files with unsynced layers and asks before reloading the open layers of
other changed files. Never touch `legacy/`.

## Task List

### Phase 1: skip download when versions match

#### Task 1a: `file_ref` field on `RanaFileLayerRef`
- **Estimate:** ~30 lines incl. tests
- **Model:** haiku 5.5 — one dataclass field plus round-trip tests in `layer_manager.py`; small context.
- **Files:** `rana_qgis_plugin/layer_management/layer_manager.py` (`RanaFileLayerRef`, `PROPERTY_KEYS`), `tests/`
- **Description:** Optional `file_ref` field persisted as `rana/file_ref`; read via `from_layer`, written by `apply_to`, cleared on unlink (already iterates `PROPERTY_KEYS`).
- **Depends on:** None
- **Acceptance:** round-trip; layers without a `file_ref` still count as Rana-linked
- **Evidence:** unit tests pass

#### Task 2a: Latest-ref lookup and pinned download for project files
- **Estimate:** ~60 lines incl. tests
- **Model:** luna 5.6 — small, but touches `loader.py` and `api.py`.
- **Files:** `rana_qgis_plugin/utils/api.py` (`latest_file_ref` wrapper), `rana_qgis_plugin/loader.py` (`download_and_open_file`, `download_and_open_vector_file`), `tests/`
- **Description:** `latest_file_ref(project_id, path)` reads the newest ref from `get_tenant_project_file_history_page` (`limit=1`). In the two project-file entry points, fetch it, then details by ref (`get_project_file_details`) and set `file_item["ref"]` so the downloader fetches exactly that version. Lookup failure (network/fetch error, empty history): fall back to today's behaviour. Publications, schematisations, scenarios untouched. No skipping yet: every open still downloads.
- **Depends on:** None (Task 1a not needed)
- **Acceptance:** project-file opens download with `ref` set; lookup failure falls back; publication path unchanged
- **Evidence:** unit tests (wrapper with faked fetch, fallback); assumes newest-first history (unverified; noted in design.md)

#### Task 2b: Classify files and skip the download when the version matches
- **Estimate:** ~70 lines incl. tests
- **Model:** sonnet 5.5 — logic in the large `loader.py`, batch flow.
- **Files:** `rana_qgis_plugin/loader.py` (`open_in_qgis` and the project-file open path), `tests/`
- **Description:** After the locked-file filter in `open_in_qgis`, classify each `OpenFileRequest`/`OpenVectorFileRequest` using `file_item["ref"]` (Task 2a) against the `file_ref` of the file's open layers: no open layers / same (all equal and local file exists) / changed (different or unstamped). Same: open from the local path without a `DownloadTask`. No open layers and changed: download as before (phase 2 adds block/confirm for changed).
- **Depends on:** Tasks 1a, 2a
- **Acceptance:** same: no `DownloadTask`; otherwise download with `ref`
- **Evidence:** loader unit tests for each class incl. missing local file

#### Task 1b: Stamp `file_ref` on open and after upload
- **Estimate:** ~45 lines incl. tests
- **Model:** luna 5.6 — mechanical stamping, but crosses the worker/main-thread boundary; needs `loader.py` + `upload.py` in context.
- **Files:** `rana_qgis_plugin/loader.py` (open callbacks, `handle_data_file_completed`), `rana_qgis_plugin/workers/upload.py` (carry `upload_result["ref"]` on the job), `tests/`
- **Description:** Opening stamps `file_item["ref"]` on the new layers. After a successful data upload, store the returned `ref` on the job in the worker and stamp all layers of the file in `handle_data_file_completed` (main thread; never touch layers from the worker).
- **Depends on:** Task 1a, Task 2a
- **Acceptance:** opened layers carry the opened ref; after upload all layers of the file carry the new ref
- **Evidence:** unit tests pass

#### Task 3: Don't rebuild an already-open layer on same-version open
- **Estimate:** ~70 lines incl. tests
- **Model:** sonnet 5.5 — touches the open functions and their callers; easy to re-apply state onto an edited layer by accident.
- **Files:** `rana_qgis_plugin/layer_management/layer_manager.py` (project-file openers: `open_rana_file_raster`, `open_rana_file_vector_layer`, `open_rana_file_wms` if it stamps a `file_ref`; small lookup helper), `rana_qgis_plugin/loader.py` (callers), `tests/`
- **Description:** At the start of the project-file openers, look in the target group for an existing layer that is the same Rana layer at the same version (match on `RanaFileLayerRef` project_id/file_id/layer_id and equal `file_ref`; layers without `layer_id`: match on file_id only when exactly one candidate). If found, return it and build nothing, so `add_layer_to_group` never removes it and `LayerRemovalSyncPrompt` is not triggered. Callers must not re-apply style/properties to the kept layer. `add_layer_to_group` and the publication openers stay unchanged.
- **Depends on:** Task 2b
- **Acceptance:** re-opening an edited, same-version layer shows no sync prompt, keeps its edits and its tree position; layer count unchanged; a different version or a publication open still replaces as before
- **Evidence:** tests with a real `QgsProject`

### Phase 2: changed files — block or confirm

#### Task 4: Find the open layers of a file
- **Estimate:** ~50 lines incl. tests
- **Model:** luna 5.6 — builds on `collect_dirty_file_groups`; needs to understand dirty tracking, no `loader.py`.
- **Files:** `rana_qgis_plugin/layer_management/layer_manager.py`, `tests/test_layer_manager.py`
- **Description:** `collect_open_file_layers(root, project_id, file_id)` in `layer_manager.py` returns the open layers of that file as a plain list. Dirtiness is not part of this task: Task 5 filters the list with the existing per-layer checks (`has_unsynced_style`, `layer_sync_state`, `evaluate_raster_data_dirty` for rasters).
- **Depends on:** None (can start in parallel with Phase 1)
- **Acceptance:** covers all layers of the file, including ones not being opened (foo when opening bar); other files ignored
- **Evidence:** unit tests with real layers pass

#### Task 5: Block or confirm in `open_in_qgis`
- **Estimate:** ~95 lines incl. tests
- **Model:** sonnet 5.5 — orchestration in `open_in_qgis`, request expansion with an unresolved detail (rebuilding vector children).
- **Files:** `rana_qgis_plugin/loader.py`, `tests/`
- **Description:** For changed files with open layers (Task 4): if any is dirty (per-layer checks listed under Task 4), drop the file and collect it for one bar warning naming the dirty layers. Otherwise collect it for one confirm dialog for the whole request: an inline `QMessageBox` (Warning icon, Yes / No, No default, tested by patching `QMessageBox`), next to the existing ">10 files" question in `open_in_qgis`, following the plugin convention of inline confirmations without their own module or `Communication.ask`. A small pure function builds the text from a mapping of file name to layer names, so it can be tested without Qt. Text: "These files may have a different version on Rana. Reloading replaces the open layers with the Rana version. Any changes that were not uploaded to Rana will be lost." followed by each file with its layers indented underneath. No aborts the request; Yes expands each confirmed file's request with its open layers (vector: add children by `layer_id`; raster: whole file) and dispatches as normal. Children are `VectorLayerRef(name, id)` / `VectorTableRef`: check how to rebuild them from an open layer (name source, telling tables from spatial layers) before starting.
- **Depends on:** Tasks 2b, 4
- **Acceptance:** blocked files skipped with warning; confirm shown at most once per request; No opens nothing; Yes reopens all open layers of the file; no sync prompt during or after the open
- **Evidence:** loader unit tests incl. a mixed batch; manual test list in design.md

## Notes
- Publications: out of scope, separate ticket; they pin their own ref and bypass the classification.
- `last_modified` (QSettings, upload conflict detection) is left untouched.
- Reviewability: Phase 1 (Tasks 1a, 2a, 1b, 2b, 3) can be its own PR; Phase 2 (4-5) a second.
- Order: 1a ✓ → 2a → 1b → 2b → 3; 4 can start any time.
- Models: haiku 5.5 (100k) only for tasks that don't need `loader.py`; luna 5.6 (200k) for medium tasks; sonnet 5.5 where judgement is needed.
- Manual UI testing: see design.md "Manual testing". No E2E tests without explicit permission.

## Progress
- [x] Task 1a: `file_ref` field on `RanaFileLayerRef`
- [x] Task 2a: Latest-ref lookup and pinned download for project files
- [x] Task 1b: Stamp `file_ref` on open and after upload
- [x] Task 2b: Classify files and skip the download when the version matches
- [x] Task 3: Don't rebuild an already-open layer on same-version open
- [x] Task 4: Find the open layers of a file
- [x] Task 5: Block or confirm in `open_in_qgis`
