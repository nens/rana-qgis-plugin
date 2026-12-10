---
feature: task_574_publication_file_organisation
status: implemented
created: 2026-12-09
decisions:
  - 20261209-1349-publication-files-and-styling-storage
  - 20261209-1410-publication-index-keys-and-layer-segment
  - 20261210-1000-download-context-style-files
---

# Publication File Organisation Design

## Overview

Opened publication layers are downloaded to a cache layout that mirrors the publication
tree (`20261208-1010`), with QML styles as sidecars next to the data. That layout keeps
only the file's stem and name, so different Rana files with the same name in one
publication folder overwrite each other, and the same layer used twice with different
styles shares one sidecar. A file used in several maps/folders is also downloaded once
per location.

This feature splits each publication's cache into a `files/` folder (data, mirroring
the Rana file path, one copy per publication) and a `styling/` folder (one QML per
publication layer, named after the layer's node path). Publication maps and layers get
index-based keys like folders already have, so the node path identifies each layer
uniquely and doubles as its style path.

## User Stories

- As a Rana user, I want to open publication layers that use different files with the
  same name, so that each layer shows its own data.
- As a Rana user, I want two publication layers of the same data with different styles
  to each show their own style.
- As a Rana user, I want a file used in several maps of a publication to be downloaded
  once.

## Storage layout

```
<cache>/<project slug>/publications/<publication name>_<publication id>/
    files/<rana file path>          e.g. files/rasters/2024/dem.tif
    styling/<node path keys>.qml    e.g. styling/0_Overview/1_Base/0_DEM.qml
```

- Publication root: unchanged (`<name>_<id>`), unique per publication.
- `files/`: the Rana file id is the file's path in the project, so mirroring it is
  unique by construction; no flattening. No `.qml` is ever written here, so QGIS cannot
  auto-apply a raster sidecar.
- `styling/`: one QML per publication layer node. Every part is a `PathSegment` key
  passed through `sanitize_path_segment` (`:` → `_`).

## Keys (amends `20261208-1000`)

| Node | Before | After |
|---|---|---|
| Map | `map:<map_id>` | `<index>:<name>`, index in `version["maps"]` |
| Folder | `<index>:<name>` | unchanged |
| Layer | none (node path ends in display name) | `<index>:<name>`, index in parent's `layers` |

- The map's Browser item path uses the same key, so Browser paths and keys stay
  identical (`20261130-1630`).
- `rana/publication_node_path` = keys of map, folders and layer, e.g. `0:Overview/1:Base/0:DEM`.
  Same-named sibling layers now get distinct node paths.
- Reordering maps/layers is a new publication version; old groups are not matched and
  old style files linger until version cleanup (deferred).

## Components

### Path helpers (`utils/local_paths.py`)
Two new functions: the `files/` path of a publication file and the `styling/` QML path
of a layer node. `get_local_publication_file_path` / `get_local_publication_dir_structure`
stay for `legacy/loader.py`.

### Publication layer data (`data_items/publication_items.py`, `utils/data_models.py`)
`build_layer_items` and the map loop build index keys for maps and give each layer its
own `PathSegment`, stored on `RanaPublicationFileData` next to `parent_segments` (which keeps
meaning "groups above the layer"). The node path and style path are derived from
`parent_segments` + `layer_segment`.

### Download (`workers/download.py`)
- `PublicationFileDownloadContext.local_file_path` → `files/<rana path>`.
- Publication style handling no longer extracts zips into the data folder. Per layer:
  - the zip is its publication style zip when it has a `style_id`, otherwise the file's
    own style zip; a vector layer takes `<layer_in_file>.qml` by name (no fallback to
    another QML), a raster takes `physical_quantity.qml` (rescaled to the raster range
    as today), else `<file stem>.qml`; anything else is ignored
    (`select_vector_qml`, `select_raster_qml`);
  - Rana properties stripped; written to the layer's `styling/` path.
- Each distinct `style_id` and the file style are fetched at most once per download.
- The download context decides, the downloader writes: downloaders only know how to
  fetch from Rana, contexts know the download's purpose and where things are stored.
  Every context implements one method, `get_style_files()`, returning the files to
  write (content, target path, whether to rescale); `RanaFileDownloader.postprocess`
  writes, strips and rescales them, without knowing the kind of context. The Files
  context builds its files from the file's style zip (same result as before, now in
  the context); the publication context returns one QML per layer. No new downloader
  class.

### Loader (`loader.py`)
`open_publication_layers` groups downloads by `(project, publication, file)`; the
folder keys leave the grouping key. The lock key is the shared `files/` path.

### Open (`layer_management/layer_manager.py`)
The publication open path passes the layer's QML path explicitly to vector/raster
opening. The Files-tree flow keeps deriving the sidecar path from the data path.

## Out of Scope

- Reusing already downloaded files instead of re-downloading (`20261204-1030` still
  applies for now). The engineer assumes reuse later; deferred to the publication
  versions and layers work. Until then, re-opening a file that is open in another
  map/folder overwrites an open file (fails on Windows).
- Cleaning up files/styles of old publication versions.
- Migrating existing caches; files download again under the new layout.
- Style upload: it regenerates QMLs from the QGIS layers (`workers/styling.py`), so the
  stored QMLs are never read back.

## Manual test paths

- Publication with two maps of the same name, two sibling folders of the same name and
  two sibling layers of the same name: open all; each appears in its own group/slot
  with its own style.
- Two layers in one folder using different Rana files with the same name
  (`a/dem.tif`, `b/dem.tif`): both show their own data.
- Same vector layer twice in one folder, one with a publication style, one without:
  each shows its own style.
- Same raster file in two maps, opened in one action: downloaded once
  (`files/…` single copy), both layers styled; raster without publication style gets
  the rescaled `physical_quantity` style.
- Inspect the cache: no `.qml` under `files/`, one QML per opened layer under `styling/`.

## Open Questions

- None blocking. Version cleanup and download reuse are deferred (see Out of Scope).
