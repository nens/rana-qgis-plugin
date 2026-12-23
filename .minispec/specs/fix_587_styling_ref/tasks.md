---
feature: fix_587_styling_ref
status: planned
created: 2026-12-23
chunk_size: adaptive
total_tasks: 5
estimated_lines: 300
---

# Use the Rana layer name in style uploads (#587) Tasks

## Overview

Implements [design.md](design.md): vector styles are named after the Rana
layer name (descriptor `meta.layers[].name` = gpkg layer name) instead of the
layer panel display name. Two independent tracks:

- **Track A (style build):** derive the Rana layer name from the source URI,
  always snapshot layers for style builds and name the rebuilt layers after the
  Rana layer name, escape QML names, drop the single-layer builder.
- **Track B (publication open):** resolve `layer_in_file` → descriptor name in
  the download context, select QML by escaped name with a `layer_in_file`
  fallback, open publication layers with the resolved name.

## Task List

### Track A: style build

#### Task 1: `rana_layer_name` helper
- **Estimate:** ~30 lines (incl. tests)
- **Model:** haiku 5.5 — small, self-contained helper with clear tests
- **Files:** `rana_qgis_plugin/utils/qgis.py`, `rana_qgis_plugin/layer_management/layer_manager.py` (comment only), `tests/utils/test_qgis.py`
- **Description:** Add `rana_layer_name(layer) -> str | None` returning
  `QgsProviderRegistry.instance().decodeUri("ogr", layer.source())["layerName"]`
  (`None` when absent / not an OGR vector layer). Docstring states the invariant
  that Rana vector layers are always opened with `layername` = Rana layer name;
  add a matching note at `open_vector_layer_from_file`.
- **Depends on:** None
- **Acceptance:** Helper returns the layername independent of `layer.name()`.
- **Evidence:** Unit tests pass for: gpkg URI, layername with spaces/special
  characters, display name differing from layername, memory layer → `None`.

#### Task 2: Always snapshot; rebuilt layers carry the Rana layer name
- **Estimate:** ~80 lines (mostly deletions and test updates)
- **Model:** luna 5.6 — mostly mechanical, but spans 7 files and their call sites
- **Files:** `rana_qgis_plugin/workers/style_layers.py`, `rana_qgis_plugin/layer_management/layer_tree_menu.py`, `rana_qgis_plugin/layer_management/close_sync_prompt.py`, `tests/workers/test_styling.py`, `tests/layer_management/test_publication_style_items.py`, `tests/layer_management/sync_prompt_helpers.py`, `tests/layer_management/test_project_close_sync_prompt.py`
- **Description:**
  - Remove `LiveLayerSource`; `capture_style_items` and
    `capture_publication_style_items` always use `capture_layer_styles`.
  - Remove the `for_close` parameter and its 4 call sites in `close_sync_prompt.py`.
  - Wrap the capture in `busy_cursor()`.
  - `build_layer`: for vector layers `setName(rana_layer_name(layer))`
    (fall back to the snapshot name if `None`); rasters keep the snapshot name.
  - Update the `style_layers.py` module docstring.
- **Depends on:** Task 1
- **Acceptance:** On-demand and on-close sync share one capture path; rebuilt
  vector layers are named after their layername.
- **Evidence:** Unit tests pass; new test: a vector layer renamed in the panel
  is rebuilt with its layername as `name()`; raster keeps the snapshot name.

#### Task 3: Builder: escaped QML names, drop single-layer builder
- **Estimate:** ~60 lines net (mostly deletions)
- **Model:** sonnet 5.5 — merging the builder classes needs design judgment and understanding of bridgestyle's behaviour
- **Files:** `rana_qgis_plugin/workers/styling.py`, `rana_qgis_plugin/utils/data_models.py`, `rana_qgis_plugin/layer_management/layer_tree_menu.py`, `tests/workers/test_styling.py`
- **Description:**
  - QML zip entries named `get_qml_name_for_layer(layer.name())`.
  - Remove `VectorStyleBuilderSingleLayer`; merge `VectorStyleBuilder` and
    `VectorStyleBuilderAllLayers` into one class; simplify `make_builder`.
  - Remove `StyleUploadItem.layer_in_file` and the `layer_in_file` parameters of
    `make_publication_style_upload_item` / `make_file_style_upload_item` and
    the argument at `capture_publication_style_items`.
- **Depends on:** Task 2 (end-to-end correctness; both touch `layer_tree_menu.py`)
- **Acceptance:** Builder output keys on `layer.name()` of the layers it is
  given, with escaped QML file names; no `layer_in_file` filtering remains.
- **Evidence:** Unit tests pass; new test with a layer named with special
  characters checks QML entry names (escaped) and style.json layer names.

### Track B: publication open

#### Task 4: Resolve publication layer name in the download context
- **Estimate:** ~90 lines (incl. tests)
- **Model:** sonnet 5.5 — threading invariant (worker vs. main thread), caching, most edge cases
- **Files:** `rana_qgis_plugin/workers/download.py`, `tests/workers/test_download_task.py`
- **Description:**
  - `PublicationFileDownloadContext` fetches the file descriptor once (worker
    thread) and maps `layer_in_file` → `meta.layers[id == layer_in_file].name`
    for vector layers.
  - Expose `layer_name(file_data) -> str | None` (next to `style_path`).
  - `select_vector_qml` takes ordered candidate names:
    `get_qml_name_for_layer(name)`, then `f"{layer_in_file}.qml"` (legacy).
  - Unresolvable vector layers (descriptor missing, no `meta`, no matching id)
    get no style file and `layer_name` → `None`.
- **Depends on:** None
- **Acceptance:** Resolved name and QML selection follow decisions 1445/1530/1540.
  The descriptor is fetched and cached during `get_style_files()` (worker
  thread); `layer_name()` only reads that cache and never does network I/O
  (it is called on the main thread in `loader.py`, next to `style_path`).
- **Evidence:** Unit tests pass for: match with id ≠ name, no match, descriptor
  without `meta`, new-format QML found, `layer_in_file` fallback found,
  new format wins when both exist, descriptor fetched once per file.

#### Task 5: Open publication vector layers by the resolved name
- **Estimate:** ~40 lines (incl. tests)
- **Model:** luna 5.6 — small change, but `loader.py` (~3.5k lines) and a 600-line test module make haiku's 100k limit tight
- **Files:** `rana_qgis_plugin/loader.py`, `rana_qgis_plugin/layer_management/layer_manager.py`, `tests/test_layer_manager.py`, `tests/loader/test_open_publication_layer.py`
- **Description:**
  - `open_downloaded_publication_layer` passes `context.layer_name(file_data)`
    for vector layers.
  - `open_rana_publication_vector_layer` opens with that name as `layername`
    instead of `ref.layer_in_file` (`layer_in_file` stays on the ref).
  - When the name is `None`: do not open, warn "Layer X not found in file Y".
  - Update `tests/loader/test_open_publication_layer.py`: mock
    `get_tenant_file_descriptor` with `meta.layers` so the existing vector
    cases still open (they would otherwise resolve to `None`).
- **Depends on:** Task 4
- **Acceptance:** Publication layers open from the gpkg layer named by the
  descriptor; unresolvable layers are not opened and the user is warned.
- **Evidence:** Unit tests pass: layer opens with `layername=<name>` when
  id ≠ name; `None` name → no layer, no group left behind, warning shown.

## Notes

- Tracks A and B are independent; tasks are implemented sequentially (1 → 5).
- No new files; ~12 files modified (incl. tests).
- Tests are bundled with each task. No new E2E tests (ask before adding any).
- Manual UI paths (after Tasks 3 and 5), see design "Testing Notes":
  file layer renamed in panel, names with special characters, publication with
  name ≠ layer_in_file, renamed publication layer, legacy publication style
  fallback, save-on-close sync, unresolvable publication layer.
- Deferred: style changes during a running upload (separate ticket), removing
  unused `rana/layer_id`, the `layer_in_file` QML fallback once old styles are re-saved.

## Progress

- [x] Task 1: `rana_layer_name` helper
- [x] Task 2: Always snapshot; rebuilt layers carry the Rana layer name
- [x] Task 3: Builder: escaped QML names, drop single-layer builder
- [x] Task 4: Resolve publication layer name in the download context
- [x] Task 5: Open publication vector layers by the resolved name
