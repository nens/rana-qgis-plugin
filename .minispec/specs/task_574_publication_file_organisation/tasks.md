---
feature: task_574_publication_file_organisation
status: implemented
created: 2026-12-09
chunk_size: adaptive
total_tasks: 5
estimated_lines: 215
---

# Publication File Organisation Tasks

## Overview

Store publication downloads as `files/<rana file path>` plus one QML per layer in
`styling/<node path keys>.qml`, and key maps and layers by `<index>:<name>`. See
`design.md` and decisions `20261209-1349`, `20261209-1410`.

## Task List

### Foundation

#### Task 1: Index keys for maps and a segment per layer [P]
- **Estimate:** ~40 lines + tests
- **Parallel:** Can run with Task 2
- **Files:** `rana_qgis_plugin/data_items/publication_items.py`,
  `rana_qgis_plugin/utils/data_models.py`,
  `rana_qgis_plugin/layer_management/layer_manager.py`,
  `tests/data_items/test_publication_items.py`, `tests/**/test_layer_manager.py`
- **Description:** Map `PathSegment` key and Browser item path become
  `<index>:<name>` (index in `version["maps"]`) instead of `map:<map_id>`. Each layer
  item gets its own `PathSegment(<index>:<name>, name)`, stored as `layer_segment` on
  `RanaPublicationFileData` (`parent_segments` keeps meaning "groups above the layer").
  `publication_layer_path_and_ref` builds `node_path` from `parent_segments` keys + the layer
  segment key. Update the `PathSegment` docstring.
- **Depends on:** None
- **Acceptance:** Sibling maps/layers with the same name get distinct keys and node
  paths; node path is e.g. `0:Overview/1:Base/0:DEM`.
- **Evidence:** Unit tests for keys and node path pass; existing publication item
  tests pass.

#### Task 2: Publication path helpers [P]
- **Estimate:** ~25 lines + tests
- **Parallel:** Can run with Task 1
- **Files:** `rana_qgis_plugin/utils/local_paths.py`, `tests/utils/test_local_paths.py`
- **Description:** Two functions: the data path
  `<cache>/<slug>/publications/<publication folder>/files/<rana file path>` and the
  style path `…/<publication folder>/styling/<key>/<key>/<key>.qml`, each part through
  `sanitize_path_segment`, result through `get_safe_local_path`. Keep
  `get_local_publication_file_path` / `get_local_publication_dir_structure` (legacy).
- **Depends on:** None
- **Acceptance:** `rasters/2024/dem.tif` and `rasters/2020/dem.tif` map to different
  paths; keys with `:` become `_`; style path ends in `.qml`.
- **Evidence:** Unit tests pass.

### Core Implementation

#### Task 3: Select one QML per publication layer
- **Estimate:** ~50 lines + tests
- **Files:** `rana_qgis_plugin/workers/download.py` (or a small function next to it),
  `tests/**/test_download_task.py`
- **Description:** Pure logic, no network, one style zip per call (the caller picks
  the publication zip or the file zip). `select_vector_qml` returns
  `<layer_in_file>.qml` by name, never another layer's QML. `select_raster_qml`
  returns `physical_quantity.qml`, else `<file stem>.qml`, with the entry name so the
  caller can rescale; anything else is ignored.
- **Depends on:** None (can start after or alongside 1/2)
- **Acceptance:** Correct QML picked for vector with/without `style_id`, raster
  with/without `style_id`, missing entries return none.
- **Evidence:** Unit tests with real in-memory zips pass.

#### Task 4: Publication context writes `files/` and `styling/`
- **Estimate:** ~50 lines + tests
- **Files:** `rana_qgis_plugin/workers/download.py`,
  `tests/workers/test_download_task.py`
- **Description:** `PublicationFileDownloadContext.local_file_path` uses the Task 2
  data path. The context gets `get_style_files()` (default: none): per layer it takes
  the publication zip (if `style_id`), else the file's zip (each fetched once, and also
  as a fallback when the publication style gives no QML), picks the QML with Task 3 and
  returns it with its Task 2 style path and a rescale flag (raster
  `physical_quantity.qml`). `get_style_files()` is the only style method of the
  context interface: `FileDownloadContext` implements it from the file's style zip
  (flat entries next to the file, raster `physical_quantity.qml` as the sidecar),
  replacing `get_style_zip(s)` and `extract_flat`. `RanaFileDownloader.postprocess`
  writes these files, strips Rana properties and rescales. Nothing is extracted next
  to the data. No new downloader class.
- **Depends on:** Tasks 1, 2, 3
- **Acceptance:** After a publication download, data is under `files/…`, no `.qml`
  under `files/`, one QML per layer under `styling/…`.
- **Evidence:** Download task tests (temp cache dir, real zips) pass.

#### Task 5: Open with explicit QML path; group downloads per publication file
- **Estimate:** ~50 lines + tests
- **Files:** `rana_qgis_plugin/layer_management/layer_manager.py`,
  `rana_qgis_plugin/loader.py`, `tests/**/test_open_publication_layer.py`
- **Description:** `open_raster_layer_from_file` and `open_vector_layer_from_file`
  take an optional `qml_path`; the Files-tree callers keep the derived sidecar path,
  the publication open functions pass the layer's style path. `open_publication_layers`
  groups by `(project, publication, file)`; `download_and_open_publication_layers`
  locks on the `files/` path.
- **Depends on:** Task 4
- **Acceptance:** The same file in two maps, opened in one action, downloads once and
  both layers get their own style.
- **Evidence:** Open/grouping tests pass; manual test paths in `design.md`.

## Notes

- Setup script skipped: it writes to a root `specs/`, which AGENTS.md forbids.
- Re-opening a file while another map has it open still overwrites it (fails on
  Windows); download reuse is deferred to the publication versions work.
- Old caches are not migrated or cleaned.
- Style upload regenerates QMLs from layers; no change needed there.

## Progress
- [x] Task 1: Index keys for maps and a segment per layer
- [x] Task 2: Publication path helpers
- [x] Task 3: Select one QML per publication layer
- [x] Task 4: Publication context writes `files/` and `styling/`
- [x] Task 5: Open with explicit QML path; group downloads per publication file
