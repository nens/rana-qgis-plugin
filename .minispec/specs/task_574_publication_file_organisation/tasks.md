---
feature: task_574_publication_file_organisation
status: planned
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
- **Description:** Pure logic, no network: given a layer (`style_id`,
  `layer_in_file`, data type) and the fetched zips (publication style zip per
  `style_id`, the file's own style zip), return the QML bytes for that layer:
  the single QML of its publication zip; else `<layer_in_file>.qml` (vector) or
  `physical_quantity.qml` / the raster QML (raster) from the file zip; else none.
- **Depends on:** None (can start after or alongside 1/2)
- **Acceptance:** Correct QML picked for vector with/without `style_id`, raster
  with/without `style_id`, missing entries return none.
- **Evidence:** Unit tests with real in-memory zips pass.

#### Task 4: Publication downloader writes `files/` and `styling/`
- **Estimate:** ~50 lines + tests
- **Files:** `rana_qgis_plugin/workers/download.py`, `rana_qgis_plugin/loader.py`,
  `tests/**/test_download_task.py`
- **Description:** `PublicationFileDownloadContext.local_file_path` uses the Task 2
  data path. New `PublicationFileDownloader(RanaFileDownloader)` whose `postprocess`
  fetches each distinct style zip once, uses Task 3 per layer, strips Rana properties,
  rescales raster styles from the file zip as today, and writes to the Task 2 style
  path. Nothing is extracted next to the data. `Loader.download_and_open` gets a
  downloader-class parameter (default `RanaFileDownloader`).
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
  uses `PublicationFileDownloader` and locks on the `files/` path.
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
- [ ] Task 3: Select one QML per publication layer
- [ ] Task 4: Publication downloader writes `files/` and `styling/`
- [ ] Task 5: Open with explicit QML path; group downloads per publication file
