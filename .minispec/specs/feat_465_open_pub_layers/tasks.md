---
feature: feat_465_open_pub_layers
status: planned
created: 2026-12-04
chunk_size: adaptive
total_tasks: 26
estimated_lines: 1135
---

# Open Publication Layers Tasks

## Overview

Implements `design.md`: open publication layers from the Browser into a mirrored
layer-panel hierarchy, sync their styles back as a new publication version, and lock
the structure (no removal, rename or move of individual nodes). One PR; every task
leaves the suite green and is committable on its own.

Sizing: small tasks (≤ ~60 lines incl. tests); Tasks 7, 15a and 15b are slightly
larger (~70–75) because they carry the open pipeline and the sync transaction.

## Task List

### Opening: eligibility

#### Task 1: `publication_open_kind`
- **Estimate:** ~40 lines
- **Model:** Haiku 5.5 · medium — pure function + parametrized tests; spec table is exact
- **Files:** `data_items/publication_items.py`, `tests/data_items/test_publication_items.py`
- **Description:** `PublicationOpenKind` enum (`VECTOR_LAYER`, `RASTER`, `SCENARIO_WMS`) and `publication_open_kind(layer, file) -> PublicationOpenKind | None` per the design table.
- **Depends on:** None
- **Acceptance:** vector/scenario need `layer_in_file`; raster always; schematisation and others `None`.
- **Evidence:** parametrized unit tests pass.

#### Task 2: Layer item Open state
- **Estimate:** ~40 lines
- **Model:** Haiku 5.5 · medium — small change in existing `actions()` pattern
- **Files:** `data_items/publication_items.py`, tests
- **Description:** Layer item with file: Open listed; disabled with tooltip "Opening <data type> from a publication is not supported" when kind is `None`; double-click is a no-op then. Layer without file unchanged.
- **Depends on:** Task 1
- **Acceptance:** action enabled state and tooltip match kind.
- **Evidence:** unit tests on `actions()` / `handleDoubleClick()` pass.

#### Task 3: Group Open state
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · medium — recursive any() over children
- **Files:** `data_items/publication_items.py`, tests
- **Description:** Map/folder/publication Open enabled when any descendant is openable. A publication whose children are not fetched yet (only the publication item fetches, `20261130-1535`) has Open enabled; bulk open (Task 13) fetches first.
- **Depends on:** Task 1
- **Acceptance:** group with only non-openable descendants shows disabled Open; unfetched publication shows enabled Open.
- **Evidence:** unit tests pass.

### Opening: refs and groups

#### Task 4: `PublicationLayerRef` [P with 1–3]
- **Estimate:** ~50 lines
- **Model:** Haiku 5.5 · medium — mirror `RanaLayerRef`
- **Files:** `layer_management/layer_manager.py`, `tests/test_layer_manager.py`
- **Description:** Frozen dataclass (project_id, publication_id, node_path as map/folder/layer names, file_id, descriptor_id, layer_in_file) with write/read to layer custom properties.
- **Depends on:** None
- **Acceptance:** round-trip write → read returns equal ref; missing props → `None`.
- **Evidence:** unit tests pass.

#### Task 5: `is_publication_linked` for the style badge
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · medium — new predicate + one call site; `is_rana_linked` must stay file-only
- **Files:** `layer_management/layer_manager.py`, `layer_management/layer_sync_state.py`, tests
- **Description:** Add `is_publication_linked(layer)`; `has_unsynced_style` returns true for file- or publication-linked layers with `style_dirty` (badge via `IndicatorManager`). `is_rana_linked` stays file-only: its other callers (`raster_watch`, `file_fingerprint`, `layer_sync_state.layer_sync_state`, `LayerTreeMenuProvider.get_group_rana_ref`) are file-data-sync paths and must ignore publication layers.
- **Depends on:** Task 4
- **Acceptance:** style-dirty publication layer is badged; publication raster is not watched/fingerprinted and never data-dirty.
- **Evidence:** unit tests pass.

#### Task 6: `find_or_create_publication_groups`
- **Estimate:** ~60 lines
- **Model:** Luna 5.6 · medium — adapts `find_or_create_rana_groups`; tag/matching details matter
- **Files:** `layer_management/layer_manager.py`, tests
- **Description:** `<project>/publications/<publication>/<map>/<folder…>` groups matched by tag + `rana/path_segment` (as `find_or_create_rana_groups`). Publication group carries `rana/project_id`, `rana/publication_id`, `rana/publication_version` (overwritten on each open).
- **Depends on:** None
- **Acceptance:** second call reuses groups; version updated.
- **Evidence:** unit tests on a `QgsProject` tree pass.

### Opening: single layer

#### Task 7: Open vector sub-layer
- **Estimate:** ~75 lines
- **Model:** Sonnet 5.5 · medium — sets the open-pipeline pattern Tasks 8–11 copy; ordering pitfalls (style before ref, read-only, style tracking)
- **Files:** `loader.py`, `layer_management/layer_manager.py`, `layer_management/layer_dirty_flags.py`, `tests/loader/`
- **Description:** `loader.open_publication_layer`: reuse `Loader.download_and_open` (async `DownloadTask`, progress, lock) with the download context passed in instead of the hardcoded `FileDownloadContext`; use `PublicationFileDownloadContext` (legacy path layout, built from a `RanaPublicationFileData` for the layer item). Lock key: `sync_key(project_id, file_id)`, as for file downloads. Add `path|layername=<layer_in_file>` into its group, apply style, then write the ref, `setReadOnly(True)`, `attach_style_tracking`. Split `attach_style_tracking(layer)` (only `styleChanged` → `style_dirty`) out of `attach_dirty_tracking`; the latter keeps the data-state setup and `afterCommitChanges` for files and calls the former. Style on open needs no new code: `PublicationFileDownloadContext.get_style_zip` already uses `style_id` with descriptor `qml.zip` fallback (formerly Task 9); this context has only run in legacy so far.
- **Depends on:** Tasks 1, 4, 6
- **Acceptance:** layer in correct group, read-only, ref present, no data-sync state; style from `style_id`, or descriptor style when `style_id` is absent; not style-dirty right after open.
- **Evidence:** loader tests with mocked download pass, including both style paths.

#### Task 8: Open raster
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · medium — copies Task 7 pattern
- **Files:** `loader.py`, `layer_management/layer_manager.py`, tests
- **Depends on:** Task 7
- **Evidence:** loader test passes.

#### Task 9: (merged into Task 7)
Publication style on open is already implemented by `PublicationFileDownloadContext`;
its tests are part of Task 7. Number kept to avoid renumbering.

#### Task 10: Re-open replaces the layer
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · medium — replace-at-index, legacy `add_layer` shows how
- **Files:** `layer_management/layer_manager.py`, tests
- **Description:** Opening a node already in the group (same name path) replaces it at the same index.
- **Depends on:** Task 7
- **Evidence:** unit test: one layer after two opens.

#### Task 11: Scenario as WMS
- **Estimate:** ~50 lines
- **Model:** Luna 5.6 · medium — adapt legacy WMS lookup; legacy code needs critical reading
- **Files:** `loader.py`, `layer_management/layer_manager.py`, tests
- **Description:** No download; descriptor `meta.layers[].code == layer_in_file` → WMS layer in its group with ref (no style sync). Reuse the native `Loader._open_scenario_wms` path (`loader.py`), not legacy `add_from_wms`.
- **Depends on:** Tasks 4, 6
- **Evidence:** loader test with mocked descriptor passes; error message when no match.

#### Task 12: Wire leaf double-click and Open
- **Estimate:** ~20 lines
- **Model:** Haiku 5.5 · low — wiring only
- **Files:** `data_items/publication_items.py`, tests
- **Depends on:** Tasks 2, 7, 11
- **Evidence:** item test asserts loader called with the right node/file.

### Opening: bulk

#### Task 13: Bulk open
- **Estimate:** ~50 lines
- **Model:** Luna 5.6 · medium — replaces placeholders; walks the item tree
- **Files:** `data_items/publication_items.py`, `loader.py`, tests
- **Description:** Open on map/folder/publication collects openable descendants, opens them, reports skipped count. Replaces placeholders `open_publication_items` / `open_all_layers`.
- **Depends on:** Tasks 3, 12
- **Evidence:** test: mixed tree opens only openable nodes; skipped count reported.

#### Task 14: Confirm above 10 files
- **Estimate:** ~20 lines
- **Model:** Haiku 5.5 · low — one confirmation dialog
- **Files:** `loader.py`, tests
- **Description:** Confirmation dialog above 10; no hard limit.
- **Depends on:** Task 13
- **Evidence:** test for 10 (no prompt) and 11 (prompt; cancel opens nothing).

### Style sync

#### Task 15a: Publication style upload task
- **Estimate:** ~70 lines
- **Model:** Luna 5.6 · medium — follows `StyleUploadTask`; partial success bookkeeping
- **Files:** `workers/styling.py`, `loader.py`, tests
- **Description:** `PublicationStyleUploadTask` (`QgsTask`, modelled on `StyleUploadTask`; legacy `PublicationStyleUploadWorker` no longer exists): per layer build `qml.zip` (existing builders) → `upload_publication_style(publication_id, base_version, file_path, …)` → `style_id`. Collects `(layer, style_id)` successes and failures; no version POST. Entry point `loader.upload_publication_styles(publication_id, items)` starts the task and hands its result to Task 15b.
- **Depends on:** Tasks 4, 6
- **Acceptance:** one failing upload does not stop the others; failures reported.
- **Evidence:** tests: all succeed → all `style_id`s collected; one fails → others collected, failure reported.

#### Task 15b: Publication version transaction
- **Estimate:** ~70 lines
- **Model:** Sonnet 5.5 · medium — conflict flow and accepted-risk semantics; only the name-path lookup and the step order come from legacy
- **Files:** `loader.py`, tests
- **Description:** Main thread, after 15a finishes with at least one success (a few short API calls, like other main-thread calls in `loader.py`):
  1. Fetch the base version: `get_publication_version_details(publication_id, version=<group version>, latest=False)`. Note: `latest` defaults to `True` and then ignores `version`.
  2. Patch `style_id`s in that fetched dict (no copy needed) via `find_publication_map_layer_from_tree` (`utils/generic.py`); name paths not found are skipped and reported.
  3. Fetch latest, set `version = latest + 1`, `upload_publication_version`.
  4. On `ConflictError`: ask "A newer version was created by <created_by> (<created_at>). Save your styles as a new version on top of it?"; on yes re-fetch latest and POST once more (repeat while conflicts occur and the user agrees); on no, report and leave layers dirty.

  Not ported from legacy (`legacy/loader.py:1448-1486`): the shallow `.copy()` (mutated the Browser's cached version), the retry loop that reused the stale latest number (retry could never succeed) and the no-op `except Exception: raise`.
- **Depends on:** Task 15a
- **Acceptance:** base version fetched with `latest=False`; retry posts a fresh number.
- **Evidence:** tests: all succeed → 1 POST; partial 15a result → POST with successes only; 409 + yes → re-fetch latest + second POST with higher number; 409 + no → no further POST.

#### Task 16: Post-sync state
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · medium — small state update after Task 15b
- **Files:** `loader.py`, tests
- **Description:** On success clear `style_dirty` on synced layers and set the publication group's version to the new one.
- **Depends on:** Task 15b
- **Evidence:** unit test passes.

#### Task 17: Lock per publication
- **Estimate:** ~25 lines
- **Model:** Luna 5.6 · low — follow existing `sync_key`/lock registry usage
- **Files:** `loader.py`, `layer_management/layer_tree_menu.py`, tests
- **Description:** `sync_key(project_id, "publication:<id>")` held from the start of Task 15a until Task 15b has finished (including the 409 question).
- **Depends on:** Task 15b
- **Evidence:** test: lock held during run, released on finish/failure.

#### Task 18: Layer-panel "Sync style(s) to Rana"
- **Estimate:** ~50 lines
- **Model:** Luna 5.6 · medium — existing menu code has several states to respect
- **Files:** `layer_management/layer_tree_menu.py`, `tests/layer_management/test_layer_tree_menu_sync.py`
- **Description:** Action on publication layers and groups (vector/raster only); enabled when something below is style-dirty and not locked; no "Sync data". The triggered handler is a stub until Task 19 connects it to the dialog.
- **Depends on:** Tasks 5, 17
- **Evidence:** menu tests for enabled/disabled states pass.

#### Task 19: `SyncDialog` "Publications" section
- **Estimate:** ~50 lines
- **Model:** Luna 5.6 · medium — extends `SyncDialog` (222 lines) without breaking file rows
- **Files:** `layer_management/sync_prompt_dialog.py`, `layer_management/layer_tree_menu.py`, tests
- **Description:** Rows = layer nodes labelled `map / folder / layer`, grouped per publication; checked rows dispatched to `loader.upload_publication_styles` (Task 15a) per publication. Replaces the Task 18 stub.
- **Depends on:** Task 18
- **Evidence:** dialog test: deselecting a row excludes it from dispatch.

#### Task 20: Close-project prompt covers publications
- **Estimate:** ~60 lines
- **Model:** Sonnet 5.5 · medium — `close_sync_prompt.py` (473 lines) is intricate; regressions affect file sync
- **Files:** `layer_management/close_sync_prompt.py`, tests
- **Description:** One dialog for file and publication changes; dispatch publication items per publication.
- **Depends on:** Task 19
- **Evidence:** close-prompt tests with mixed file/publication changes pass.

### Restrictions

#### Task 21: Non-removable layers
- **Estimate:** ~15 lines
- **Model:** Haiku 5.5 · low — flag change + test
- **Files:** `layer_management/layer_manager.py`, tests
- **Description:** Clear `Removable` on publication layers when opening.
- **Depends on:** Task 7
- **Acceptance:** re-open (Task 10) still replaces the layer (verify that removing it in code ignores the flag).
- **Evidence:** unit tests on layer flags and on re-open after the flag is cleared.

#### Task 22: "Remove publication"
- **Estimate:** ~60 lines
- **Model:** Luna 5.6 · high — includes QGIS behaviour investigation (Delete key) + prompt flow
- **Files:** `layer_management/layer_tree_menu.py`, tests
- **Description:** First verify QGIS refuses removing a group with required layers via menu and Delete key. Action on top publication group only: sync prompt for unsynced styles (Task 20 machinery) → restore `Removable` → remove group.
- **Depends on:** Tasks 20, 21
- **Evidence:** tests: cancel keeps group; continue removes it; finding on Delete key noted in Notes.

### Guards (last)

#### Task 23: Rename — disable menu entry
- **Estimate:** ~30 lines
- **Model:** Luna 5.6 · high — investigation of QGIS internal action identification
- **Files:** `layer_management/layer_tree_menu.py`, tests
- **Description:** First find how QGIS identifies its Rename action (objectName/text/translations); disable it for publication nodes.
- **Depends on:** Task 6
- **Evidence:** menu test; finding noted in Notes.

#### Task 24: Rename — revert on `nameChanged`
- **Estimate:** ~50 lines
- **Model:** Luna 5.6 · medium — signal re-entrancy (deferred restore)
- **Files:** `layer_management/layer_manager.py` or new small guard module, tests
- **Description:** Restore stored name (deferred via `QTimer.singleShot(0)`), message-bar hint. Covers F2 and Layer Properties.
- **Depends on:** Task 23
- **Evidence:** test: `setName` on a publication node is reverted.

#### Task 25: Move — disable menu entries
- **Estimate:** ~25 lines
- **Model:** Haiku 5.5 · medium — reuses Task 23 identification approach
- **Files:** `layer_management/layer_tree_menu.py`, tests
- **Description:** Disable "Move to Top", "Move Out of Group", "Group Selected" for publication nodes.
- **Depends on:** Task 23 (same action-identification approach)
- **Evidence:** menu test.

#### Task 26: Move — drag/drop event filter
- **Estimate:** ~60 lines
- **Model:** Luna 5.6 · high — Qt event filter + install/remove lifecycle; escalate to Sonnet if tests prove hard
- **Files:** new `layer_management/publication_move_guard.py` (event filter class), `rana_qgis_plugin.py` (install/remove), tests
- **Description:** Viewport filter rejects DragEnter/DragMove/Drop when selection contains publication nodes or the target is inside a publication group.
- **Depends on:** Task 6
- **Evidence:** unit test sends synthetic drag events; manual drag check.

## Notes

- Model choice (prices per 1M tokens in/out: Haiku 5.5 $0.10/$0.50, Luna 5.6
  $0.20/$1.20, Sonnet 5.5 $2/$10): Haiku for small pattern-following tasks (each fits
  well within ~100k tokens: point it at the exact files/functions in the task);
  Luna 5.6 for tasks needing investigation or careful integration; Sonnet only where a
  mistake is costly or the code is intricate (Tasks 7, 15b, 20). Tally: 12 Haiku,
  11 Luna, 3 Sonnet. Escalate one tier if a task fails its evidence twice.

- Removed from scope: version-mismatch prompt (legacy behaviour instead, decision
  `20261204-1100`); re-applying restrictions on project read (deferred until project
  saving is supported, decision `20261204-1040`).
- One new file (Task 26); everything else modifies existing modules.
- Per AGENTS.md: commit only touched files; E2E not run locally.
- Manual test paths: see design.

## Progress
- [x] Task 1: `publication_open_kind`
- [ ] Task 2: Layer item Open state
- [ ] Task 3: Group Open state
- [ ] Task 4: `PublicationLayerRef`
- [ ] Task 5: `is_publication_linked` for the style badge
- [ ] Task 6: `find_or_create_publication_groups`
- [ ] Task 7: Open vector sub-layer
- [ ] Task 8: Open raster
- [x] Task 9: (merged into Task 7)
- [ ] Task 10: Re-open replaces the layer
- [ ] Task 11: Scenario as WMS
- [ ] Task 12: Wire leaf double-click and Open
- [ ] Task 13: Bulk open
- [ ] Task 14: Confirm above 10 files
- [ ] Task 15a: Publication style upload task
- [ ] Task 15b: Publication version transaction
- [ ] Task 16: Post-sync state
- [ ] Task 17: Lock per publication
- [ ] Task 18: Layer-panel "Sync style(s) to Rana"
- [ ] Task 19: `SyncDialog` "Publications" section
- [ ] Task 20: Close-project prompt covers publications
- [ ] Task 21: Non-removable layers
- [ ] Task 22: "Remove publication"
- [ ] Task 23: Rename — disable menu entry
- [ ] Task 24: Rename — revert on `nameChanged`
- [ ] Task 25: Move — disable menu entries
- [ ] Task 26: Move — drag/drop event filter
