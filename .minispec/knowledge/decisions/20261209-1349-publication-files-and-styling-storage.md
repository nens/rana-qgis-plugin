---
type: decision
id: 20261209-1349-publication-files-and-styling-storage
date: 2026-12-09
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/utils/local_paths.py
  - rana_qgis_plugin/workers/download.py
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/layer_management/layer_manager.py
tags: [publications, download, cache, styling]
participants: [engineer, implementation-agent]
---

# Publication storage: one `files/` and one `styling/` folder per publication

## Context

The cache layout of `20261208-1010` mirrors the publication tree:
`<publication name>_<publication id>/<segment keys>/<stem>/<name>`, with styles as
sidecar QMLs next to the data. Two problems remain:

- Only the file's stem and name are kept, so two files with the same name from
  different Rana directories (`rasters/2024/dem.tif`, `rasters/2020/dem.tif`) in one
  publication folder write to the same path.
- Sidecar QMLs are named after the layer in the file (vector) or the file stem
  (raster), so the same layer used twice in one folder with different `style_id`s
  shares a sidecar; last download wins.

In addition, a file used in several maps/folders is downloaded once per location, and
the storage folder names (`map_12/0_Base`) are not recognisable.

## Options Considered

### Option A: Keep the tree, store the full Rana file path under the folder keys
- ✅ Smallest change; fixes the file-name collision
- ❌ Same layer with different styles in one folder still collides
- ❌ Still one download per map/folder

### Option B: Flat `files/` folder per publication, styles beside the data
- ✅ One download per file per publication
- ❌ Sidecar styles collide across the whole publication

### Option C: Folder per layer (leaf) under suffixed map/folder names
- ✅ No collisions
- ❌ One download per layer, even for layers of the same file

### Option D: Separate `files/` and `styling/` folders per publication
- ✅ No collisions: data is unique by Rana file path, styles are unique per layer node
- ✅ One download per file per publication
- ✅ Styles belong to layer nodes, matching the API (`style_id` per layer)
- ❌ Styles are no longer sidecars; the download writes one QML per layer and opening
  passes that QML path explicitly

## Decision

**Option D.**

```
<cache>/<project slug>/publications/<publication name>_<publication id>/
    files/<rana file path>          e.g. files/rasters/2024/dem.tif
    styling/<node path keys>.qml    e.g. styling/0_Overview/1_Base/0_DEM.qml
```

- `files/` mirrors the Rana file path (no flattening): unique by construction and
  readable. `files/` never contains a `.qml`, so QGIS cannot auto-apply a raster
  sidecar.
- `styling/` holds exactly one QML per publication layer node: the QML of its
  publication style (`style_id`), or otherwise the matching entry of the file's own
  style (`<layer_in_file>.qml` for vectors, the rescaled `physical_quantity.qml` for
  rasters). Rana bookkeeping is stripped as before.
- Every `styling/` name is derived from the layer's node path keys
  (`20261209-1410-publication-index-keys-and-layer-segment`):
  `styling/0_Overview/1_Base/0_DEM.qml`. The index is the position in the parent's API
  list. Map ids are not used: reordering creates a new publication version, after
  which the maps are cleaned out anyway.
- Downloads are grouped by `(project, publication, file)`; the download lock is keyed
  by the shared `files/` path.
- Style upload is unaffected: it regenerates QMLs from the QGIS layers
  (`workers/styling.py`), so stored QMLs are never read back.

## Consequences

- Replaces the cache path of `20261208-1010`; the grouping and style-zip ordering of
  that decision no longer apply to publications.
- A file shared by several maps/folders is one local file; re-opening it while a layer
  using it is open would overwrite an open file. The engineer assumes downloaded files
  will be reused; how and when is deferred to the publication versions and layers
  work, and does not affect this layout.
- Existing caches are not migrated; files download again under the new layout.
- The Files-tree flow (sidecar styles) is unchanged.

## Updates

- 2026-12-10: the download writes the styles through the context's
  `get_style_files()` and the layer's style path is passed explicitly to the layer
  opener (`20261210-1000-download-context-style-files`). A layer whose style cannot
  be found gets no QML and opens unstyled; a publication style without a QML for the
  layer falls back to the file's own style.
