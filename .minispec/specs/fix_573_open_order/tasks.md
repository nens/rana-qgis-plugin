---
feature: fix_573_open_order
status: done
created: 2026-12-21
chunk_size: adaptive
total_tasks: 5
estimated_lines: 300
---

# Match Layer Panel Order to Datasource Order — Tasks

## Overview

Implements the design in `design.md`: give every Rana-created group and
layer a sibling order key `(int, str)` and insert by it instead of
appending. See the linked decisions for why.

No task creates a new file; everything lands in
`rana_qgis_plugin/layer_management/layer_manager.py`,
`rana_qgis_plugin/loader.py`, and `tests/test_layer_manager.py`.

Each task's tests cover only that task's behavior; Task 5 adds only the
cross-cutting tests no other task has.

## Task List

### Foundation

#### Task 1: Order-key and insertion helpers
- **Estimate:** ~50 lines (incl. tests)
- **Files:** `layer_manager.py`, `tests/test_layer_manager.py`
- **Description:**
  - `publication_order_key(segment: PathSegment) -> tuple[int, str]`:
    parses `"{index}:{name}"` into `(int(index), name.lower())`; any other
    key becomes `(0, segment.name.lower())`.
  - `order_key_insert_index(sibling_keys: list[tuple[int, str] | None], key) -> int`:
    index before the first non-`None` sibling key greater than `key`, else
    `len(sibling_keys)`.
  - Read/write helpers for the JSON `rana/order_key` property on a layer
    tree node or layer (returning `None` when absent or unparsable).
- **Depends on:** None
- **Acceptance:** Tests: `"10:x"` sorts after `"2:x"`; plain keys become
  `(0, name)`; insert index is correct amid keyed siblings; `None`
  siblings are skipped.
- **Evidence:** `pytest tests/test_layer_manager.py -k order_key` passes.

### Core Implementation

#### Task 2: Insert groups by key
- **Estimate:** ~70 lines
- **Files:** `layer_manager.py` (`add_group_in_canonical_order`,
  `_CANONICAL_GROUP_ORDER`, `find_or_create_group`,
  `find_or_create_rana_file_group`, `find_or_create_publication_groups`),
  `tests/test_layer_manager.py`
- **Description:** This is the main fix for opening files.
  - `find_or_create_group(parent, segment, identity, order_key)` finds or
    creates one child group; a newly created group is inserted via Task 1's
    insert index and gets `rana/order_key`. Existing groups are not moved.
    The two helpers below each walk their own path with it (no generic
    multi-segment walker).
  - `find_or_create_rana_file_group(parents, project_id, leaf_is_file=True)`
    computes keys: project `(0, name)`, `files` `(0, "files")`, folders
    `(0, name)`, leaf `(1, name)` when `leaf_is_file`.
  - `find_or_create_publication_groups` computes keys: project
    `(0, name)`, `publications` `(1, "publications")`, publication
    `(0, name)`, then `publication_order_key` for each map/folder segment.
  - Remove `add_group_in_canonical_order` and `_CANONICAL_GROUP_ORDER`.
- **Depends on:** Task 1
- **Acceptance:** Tests: file groups created out of browser order end up
  in browser order; folders sort before files; `files` stays before
  `publications` whichever is created first; publication map groups
  follow manifest index; an unkeyed user group between them is not
  moved. Existing `TestFindOrCreateGroups` tests still pass.
- **Evidence:** `pytest tests/test_layer_manager.py` passes.

#### Task 3: Insert layers by key
- **Estimate:** ~70 lines
- **Files:** `layer_manager.py:469-760` (`add_layer_to_group`,
  `open_vector_layer_from_file`, the six `open_rana_*` layer functions),
  `tests/test_layer_manager.py`
- **Description:**
  - `add_layer_to_group(layer, group, order_key)`: required key; stores
    it, then inserts via Task 1's insert index over the group's children.
    A replaced layer (same name + source) is removed first and re-inserted
    through the same path (no old-index special case).
  - `open_vector_layer_from_file` gains `order_key` and passes it through
    (it adds the layer after loading the style).
  - Callers pass: file vector layers/tables and file WMS layers
    `(0, display_name.lower())`; file raster `(0, display_name.lower())`;
    publication vector/raster/WMS `publication_order_key(layer_segment)`.
    The publication functions need the layer segment; take it from
    `publication_layer_path_and_ref` (extend its return or pass
    `file_data.layer_segment` from `loader.py:2790,2949`).
- **Depends on:** Task 1
- **Acceptance:** Tests: layers of one file added in non-alphabetical
  order end up alphabetical; a publication layer and a publication folder
  group in the same map interleave by manifest index; a re-opened layer
  is replaced in its keyed position; an unkeyed layer is not moved.
- **Evidence:** `pytest tests/test_layer_manager.py` passes.

#### Task 4: Order the schematisation group
- **Estimate:** ~40 lines (incl. investigation)
- **Files:** `layer_manager.py` (`open_rana_schematisation`),
  `simulation/utils.py` (`load_local_schematisation`), the schematisation
  editor (`load_schematisation`, `LayersManager.create_groups`),
  `tests/test_layer_manager.py`
- **Description:** The editor always creates its own group and appends it,
  and the group cannot be moved afterwards (see Notes). So the editor takes
  a plain `group_index` and creates the group there. `open_rana_schematisation`
  pre-creates the folder path (`leaf_is_file=False`), computes the index
  from the sibling keys without the group the editor will remove, and tags
  the group with `(1, group_name.lower())` afterwards.
  `load_local_schematisation` checks the editor's signature once instead of
  chained `TypeError` fallbacks. Group contents are out of scope.
- **Depends on:** Task 2
- **Acceptance:** A schematisation group opened after file groups in the
  same folder ends up at its browser position among them, with its layers
  intact; reopening a group the editor removes gives no off-by-one.
- **Evidence:** `pytest tests/test_layer_manager.py` and the editor's tests
  pass.

### Integration & Polish

#### Task 5: Cross-cutting ordering tests
- **Estimate:** ~50 lines
- **Files:** `tests/test_layer_manager.py`
- **Description:** Only what Tasks 1-4 don't already cover:
  - Out-of-order arrival through the real `open_rana_file_*` and
    `open_rana_publication_*` functions (with a small GPKG fixture via
    `_create_test_gpkg`): opening files from several folders in reverse
    browser order produces the browser's full tree order.
  - A user-added layer between Rana layers stays put while more Rana
    layers are opened around it through the real functions.
- **Depends on:** Task 2, Task 3, Task 4
- **Acceptance:** New tests pass; no duplication of Task 1-4 tests.
- **Evidence:** `pytest tests/test_layer_manager.py` passes in full.

## Notes

- Tasks 2 and 3 can be done in either order (both depend only on Task 1)
  but touch the same file; do them one after the other.
- Task 1 helpers are justified by 3+ call sites (Tasks 2, 3, 4).
- `add_layer_to_qgs_project` (simulation wizard) is out of scope.
- Downloads are not made to complete in order; no task touches
  `DownloadTask` or the task manager.

## Notes (Task 4 reuse check)

- Outcome B: `threedi_schematisation_editor` `UserLayerManager.create_groups`
  removes existing groups and always appends a fresh main group via
  `create_tree_group`, so pre-created leaves are not reused.
- Moving the group after load is not possible: detaching a group makes
  `QgsLayerTreeRegistryBridge` queue removal of its layers from the project,
  leaving the group empty.
- Resolution: the editor (branch `feat_452_support_rdc_layer_management`)
  takes `group_index: int | None` and creates the group at that index after
  its own `remove_groups()`. We compute the index from sibling order keys,
  excluding any group the editor will remove itself (same name or same gpkg
  path), and only tag the group afterwards. Plain data only; no callbacks
  between plugins.
- `load_local_schematisation` checks the editor signature once with
  `inspect.signature` instead of chained `TypeError` fallbacks.

## Progress

- [x] Task 1: Order-key and insertion helpers
- [x] Task 2: Insert groups by key
- [x] Task 3: Insert layers by key
- [x] Task 4: Order the schematisation group
- [x] Task 5: Cross-cutting ordering tests
