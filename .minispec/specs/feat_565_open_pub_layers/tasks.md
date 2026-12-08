---
feature: feat_565_open_pub_layers
status: complete
created: 2026-12-04
chunk_size: adaptive
total_tasks: 19
estimated_lines: 445
---

# Open Publication Layers Tasks

## Overview

Implements `design.md`: open publication layers from the Browser into a mirrored
layer-panel hierarchy, read-only for data. Style sync, removal/rename/move restrictions
and the metadata model are not in this feature. One PR; every task leaves the suite
green and is committable on its own. Tasks 12–19 were added after review and refine or
replace parts of Tasks 4, 5, 10 and 11 (noted there).

Sizing: small tasks (≤ ~60 lines incl. tests); Task 5 is slightly larger (~75) because
it carries the open pipeline.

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
- **Description:** Layer item with file: Open listed; disabled with tooltip "Opening <data type> from a publication is not supported" when kind is `None`; double-click shows the same message as a warning and opens nothing. Layer without file unchanged.
- **Depends on:** Task 1
- **Acceptance:** action enabled state and tooltip match kind.
- **Evidence:** unit tests on `actions()` / `handleDoubleClick()` pass.

#### Task 3: Group Open state
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · medium — recursive any() over children
- **Files:** `data_items/publication_items.py`, tests
- **Description:** Map/folder/publication Open enabled when any descendant is openable. A publication whose children are not fetched yet (only the publication item fetches, `20261130-1535`) has Open enabled; bulk open (Task 10) fetches first.
- **Depends on:** Task 1
- **Acceptance:** group with only non-openable descendants shows disabled Open; unfetched publication shows enabled Open.
- **Evidence:** unit tests pass.

### Opening: groups

#### Task 4: `find_or_create_publication_groups`
- **Estimate:** ~60 lines
- **Model:** Luna 5.6 · medium — adapts `find_or_create_rana_file_group`; tag/matching details matter
- **Files:** `layer_management/layer_manager.py`, tests
- **Description:** `<project>/publications/<publication>/<map>/<folder…>` groups matched by tag + `rana/path_segment` (as `find_or_create_rana_file_group`). All groups carry `rana/project_id` and `rana/publication_id`; the publication group carries `rana/publication_version` (version overwritten on each open). Refined by Tasks 15 (segment keys), 16 (adopting untagged groups) and 17 (version only on the publication group).
- **Depends on:** None
- **Acceptance:** second call reuses groups; version updated.
- **Evidence:** unit tests on a `QgsProject` tree pass.

### Opening: single layer

#### Task 5: Open vector sub-layer
- **Estimate:** ~75 lines
- **Model:** Sonnet 5.5 · medium — sets the open-pipeline pattern Tasks 6–9 copy; ordering pitfalls (read-only, ref written before group insert completes)
- **Files:** `loader.py`, `layer_management/layer_manager.py`, tests
- **Description:** (Replaced by `Loader.open_publication_layers` in Task 14; the lock key became the local path.) `loader.open_publication_layer`: reuse `Loader.download_and_open` (async `DownloadTask`, progress, lock) with the download context passed in instead of the hardcoded `FileDownloadContext`; use `PublicationFileDownloadContext` (legacy path layout, built from a `RanaPublicationFileData` for the layer item). Lock key: `sync_key(project_id, file_id)`, as for file downloads. Add `path|layername=<layer_in_file>` into its group, apply the publication style (`PublicationFileDownloadContext.get_style_zip`: `style_id`, fallback to descriptor `qml.zip`; already implemented, only run in legacy so far), write the minimum open metadata (see design "Open metadata (minimum)"), then `setReadOnly(True)`.
- **Depends on:** Tasks 1, 4
- **Acceptance:** layer in correct group, read-only, metadata present; style from `style_id`, or descriptor style when `style_id` is absent.
- **Evidence:** loader tests with mocked download pass, including both style paths.

#### Task 6: Open raster
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · medium — copies Task 5 pattern
- **Files:** `loader.py`, `layer_management/layer_manager.py`, tests
- **Depends on:** Task 5
- **Evidence:** loader test passes.

#### Task 7: Re-open replaces the layer
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · medium — replace-at-index, legacy `add_layer` shows how
- **Files:** `layer_management/layer_manager.py`, tests
- **Description:** Opening a node already in the group (same name path) replaces it at the same index.
- **Depends on:** Task 5
- **Evidence:** none needed: no code change. The publication cache path has no version, so a re-open yields the same name and source and `add_layer_to_group` already replaces the layer at its index (as for file layers).

#### Task 8: Scenario as WMS
- **Estimate:** ~50 lines
- **Model:** Luna 5.6 · medium — adapt legacy WMS lookup; legacy code needs critical reading
- **Files:** `loader.py`, `layer_management/layer_manager.py`, tests
- **Description:** No download; descriptor `meta.layers[].code == layer_in_file` → WMS layer in its group with the minimum open metadata. Reuse the native `Loader._open_scenario_wms` path (`loader.py`), not legacy `add_from_wms`.
- **Depends on:** Tasks 1, 4
- **Evidence:** loader test with mocked descriptor passes; error message when no match.

#### Task 9: Wire leaf double-click and Open
- **Estimate:** ~20 lines
- **Model:** Haiku 5.5 · low — wiring only
- **Files:** `data_items/publication_items.py`, tests
- **Depends on:** Tasks 2, 5, 8
- **Evidence:** item test asserts loader called with the right node/file.

### Opening: bulk

#### Task 10: Bulk open
- **Estimate:** ~50 lines
- **Model:** Luna 5.6 · medium — replaces placeholders; walks the item tree
- **Files:** `data_items/publication_items.py`, `loader.py`, tests
- **Description:** Open on map/folder/publication collects openable descendants, opens them, reports skipped count. Replaces placeholders `open_publication_items` / `open_all_layers`. Since Task 14 the items build requests and hand them to the loader once.
- **Depends on:** Tasks 3, 9
- **Evidence:** test: mixed tree opens only openable nodes; skipped count reported.

#### Task 11: Confirm above 10 files
- **Estimate:** ~20 lines
- **Model:** Haiku 5.5 · low — one confirmation dialog
- **Files:** `loader.py`, tests
- **Description:** Confirmation dialog above 10; no hard limit. Since Task 14 the confirmation lives in `Loader.open_publication_layers` and counts downloads.
- **Depends on:** Task 10
- **Evidence:** test for 10 (no prompt) and 11 (prompt; cancel opens nothing).

#### Task 12: Publication in the cache path
- **Estimate:** ~20 lines
- **Model:** Haiku 5.5 · low — one path function and its test
- **Files:** `workers/download.py`, `loader.py`, tests
- **Description:** The context makes `<publication name>_<publication id>` the first
  item of the publication tree; the path functions keep their signatures.
- **Depends on:** none
- **Evidence:** test: same map keys in two publications give different paths.

#### Task 13: Download context for several layers
- **Estimate:** ~60 lines
- **Model:** Sonnet 5.5 · medium — touches the download pipeline
- **Files:** `workers/download.py`, `data_models.py`, tests
- **Description:** `PublicationFileDownloadContext` takes a list of layers of one file;
  `AbstractDownloadContext.get_style_zips()`; `postprocess` extracts each zip.
- **Depends on:** Task 12
- **Evidence:** test: two layers with different styles both end up on disk; layers
  sharing a `style_id` fetch it once.

#### Task 14: `open_publication_layers` and grouped bulk open
- **Estimate:** ~100 lines
- **Model:** Sonnet 5.5 · medium — lock, callbacks and grouping
- **Files:** `loader.py`, `publication_items.py`, tests
- **Description:** Group by download target; one download and one callback per group;
  single double-click uses a group of one; failed layers reported via the bar.
- **Depends on:** Task 13
- **Evidence:** test: three layers from one file open after one download; layers in
  different folders download separately; one invalid layer does not block the rest.

#### Task 15: Path segments for publication groups
- **Estimate:** ~120 lines
- **Model:** Sonnet 5.5 · medium — touches Browser items, group lookup, node path, cache path
- **Files:** `data_models.py`, `publication_items.py`, `layer_manager.py`, `workers/download.py`, `loader.py`, tests
- **Description:** `PathSegment(key, name)`; maps `map:<map_id>`, folders `<index>:<name>`; `find_or_create_groups` matches on the key and shows the name; node path and cache path built from the keys; `publication_layer_path_and_ref` replaces two copies in the loader; `open_publication_layers` takes the open kind and warns for kinds it cannot handle.
- **Depends on:** Tasks 4, 14
- **Evidence:** test: two same-named sibling folders give two groups with separate cache paths.

#### Task 16: Adopt untagged groups
- **Estimate:** ~40 lines
- **Model:** Haiku 5.5 · low — one function plus tests
- **Files:** `layer_manager.py`, tests
- **Description:** `find_or_create_groups` adopts an untagged group with the same name (unless it carries another owner's identity) instead of creating an empty copy; removes the unused `find_or_create_rana_group`. Fixes the duplicate path next to a schematisation created by the editor.
- **Depends on:** Task 15
- **Evidence:** tests: reuse and tagging; no adoption of another project's group.

#### Task 17: Version stamp on the publication group
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · low — split one function into steps
- **Files:** `layer_manager.py`, tests
- **Description:** `find_or_create_publication_groups` resolves the shared root, then the publication group (version stamp), then the rest of the path without a stamp.
- **Depends on:** Task 4
- **Evidence:** tests: only the publication group carries `rana/publication_version`; reopening updates it.

#### Task 18: Remove the old layer managers
- **Estimate:** ~300 lines removed
- **Model:** Haiku 5.5 · low — deletion with grep checks
- **Files:** `layer_manager.py`
- **Description:** Remove `LayerManager`, `PublicationLayerManager`, `open_file_via_layer_manager` and the imports only they used; the module-level functions replace them.
- **Depends on:** Tasks 14, 16
- **Evidence:** no non-legacy references remain; suite green.

#### Task 19: Feedback for a double-click that opens nothing
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · low — one method and tests
- **Files:** `publication_items.py`, tests
- **Description:** `handleDoubleClick` on a layer that cannot be opened shows `bar_warn` (same text as the tooltip, or "file not found") and returns True; bulk open keeps its skipped summary.
- **Depends on:** Task 2
- **Evidence:** tests for unsupported type and missing file.

## Notes

- Renumbered from feat_465 (old → new): 1→1, 2→2, 3→3, 6→4, 7→5, 8→6, 10→7, 11→8,
  12→9, 13→10, 14→11. Removed: old 4 (`PublicationLayerRef`, moved to feat_566 Task 1
  scope), old 5 (`is_publication_linked`, style badge), old 9 (merged placeholder), old
  15a–20 (style sync), old 21–26 (removal/rename/move restrictions, feat_567).
- Task 4 no longer depends on a ref class; Task 5 writes the minimum open metadata
  directly. Metadata names and final model: feat_566 Task 1.
- Model choice (prices per 1M tokens in/out: Haiku 5.5 $0.10/$0.50, Luna 5.6
  $0.20/$1.20, Sonnet 5.5 $2/$10): Haiku for small pattern-following tasks; Luna 5.6
  for tasks needing investigation or careful integration; Sonnet only for Task 5, the
  intricate pipeline. Tally: 7 Haiku, 3 Luna, 1 Sonnet. Escalate one tier if a task
  fails its evidence twice.
- Tasks 12–14 and 15 resulted from review: styles belong to the layer node, so one
  file download serves several layers (decisions `20261208-1000`, `20261208-1010`).
- Deferred, see design "Open Questions": layer order in the layer panel, the deprecated
  style field and endpoint.
- Per AGENTS.md: commit only touched files; E2E not run locally.
- Manual test paths: see design.

## Progress
- [x] Task 1: `publication_open_kind`
- [x] Task 2: Layer item Open state
- [x] Task 3: Group Open state
- [x] Task 4: `find_or_create_publication_groups`
- [x] Task 5: Open vector sub-layer
- [x] Task 6: Open raster
- [x] Task 7: Re-open replaces the layer (no change needed)
- [x] Task 8: Scenario as WMS
- [x] Task 9: Wire leaf double-click and Open
- [x] Task 10: Bulk open
- [x] Task 11: Confirm above 10 files
- [x] Task 12: Publication in the cache path
- [x] Task 13: Download context for several layers
- [x] Task 14: `open_publication_layers` and grouped bulk open
- [x] Task 15: Path segments for publication groups
- [x] Task 16: Adopt untagged groups
- [x] Task 17: Version stamp on the publication group
- [x] Task 18: Remove the old layer managers
- [x] Task 19: Feedback for a double-click that opens nothing
