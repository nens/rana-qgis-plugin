---
feature: fix_587_styling_ref
status: planned
created: 2026-12-23
issue: https://github.com/nens/rana-qgis-plugin/issues/587
decisions:
  - 20261223-1445-resolve-publication-layer-name-in-download-worker
  - 20261223-1500-derive-rana-layer-name-from-source-uri
  - 20261223-1515-always-snapshot-layers-for-style-builds
  - 20261223-1530-qml-naming-and-publication-fallback
  - 20261223-1540-fail-unresolvable-publication-layer
supersedes_decisions:
  - 20261218-0813-layer-id-from-descriptor-at-open
  - 20261218-0830-missing-layer-id-no-fallback
---

# Use the Rana layer name in style uploads (#587) Design

## Overview

Vector style uploads name layers (QML entries in `qml.zip` and layers in
style.json) after `layer.name()`, the display name in the QGIS layer panel.
The web client selects styles by the file descriptor's `meta.layers[].name`
(the **Rana layer name**, equal to the layer name in the gpkg). Styles break
when a layer is renamed in the panel, and for publications, whose display name
is the publication layer name. Publication style uploads are additionally
aborted when the display name differs from `layer_in_file`.

The fix: every Rana vector layer is opened with `|layername=<Rana layer name>`;
the style build reads the Rana layer name back from the layer source, builds
on renamed snapshot copies so bridgestyle emits the right names, and QML files
are named with one escaping helper on both upload and open.

Resolves rana#5547 and rana-qgis-plugin#577.

## Terminology

- **Display name**: `layer.name()`, label in the layer panel; user-editable.
- **Rana layer name**: descriptor `meta.layers[].name` = layer (table) name in the gpkg.
- **`layer_in_file`**: publication layer field; matches descriptor `meta.layers[].id`.
- **Source URI**: `layer.source()`, e.g. `/path/file.gpkg|layername=pipes`.

## User Stories

- As a user, I want styles I sync from a vector layer to show in the web client
  even after I renamed the layer in the layer panel.
- As a user, I want to sync the style of an opened publication layer even when
  its publication name differs from the layer name in the file.
- As a user, I want styles of layers with special characters in their name to
  load when I open the layer.
- As a user, I want the style that is uploaded to be the style at the moment I
  clicked Sync.

## Acceptance Criteria

Style sync works (QGIS → web client and QGIS → QGIS on reopen) when:

- the publication layer name (set in the FE) differs from `layer_in_file`
- an opened publication layer is renamed in the layer panel
- an opened file vector layer is renamed in the layer panel

And:

- publication styles uploaded before this fix (`{layer_in_file}.qml`) still load
- a publication vector layer whose `layer_in_file` matches no descriptor layer
  is not opened and the user gets a warning

## Components

### Rana layer name helper (new)

`rana_layer_name(layer) -> str | None` in `utils/qgis.py`: returns
`QgsProviderRegistry.instance().decodeUri("ogr", layer.source())["layerName"]`.
Documents the invariant that Rana vector layers are always opened with
`layername` = Rana layer name (also documented at `open_vector_layer_from_file`).

### Publication download context (`workers/download.py`)

`PublicationFileDownloadContext` fetches the file descriptor once per file
(worker thread) and resolves, for each vector layer,
`meta.layers[id == layer_in_file].name`. The resolved name is carried on the
layer's file data and used:

- to select the QML: `select_vector_qml` takes candidate names, in order
  `get_qml_name_for_layer(name)`, then `{layer_in_file}.qml` (legacy uploads);
- as `|layername=` when opening the layer.

If the descriptor cannot be fetched or no id matches, the layer is not opened
and a warning is shown.

### Publication open (`layer_management/layer_manager.py`)

`open_rana_publication_vector_layer` opens with the resolved Rana layer name
instead of `ref.layer_in_file`. `layer_in_file` stays on the ref (stored as
before); no new custom properties.

### File open

Unchanged: `open_layer` / `open_file` already open with the gpkg layer name, and
`open_vector_layer_from_file` already looks up `get_qml_name_for_layer(name)`.

### Layer snapshots (`workers/style_layers.py`)

- `LiveLayerSource` is removed; all style syncs use `capture_layer_styles`.
- `build_layer` names rebuilt vector layers `rana_layer_name(layer)`; rasters
  keep the snapshot display name.

### Style builder (`workers/styling.py`)

- QML zip entries: `get_qml_name_for_layer(layer.name())` (rebuilt layers carry
  the Rana layer name).
- `convertGroup` receives the rebuilt layers, so style.json uses the Rana layer name.
- `VectorStyleBuilderSingleLayer` is removed (publication items already contain
  exactly one layer); `VectorStyleBuilder` and `VectorStyleBuilderAllLayers`
  can be merged.
- `StyleUploadItem.layer_in_file` and the `layer_in_file` parameters of
  `make_publication_style_upload_item` / `make_file_style_upload_item` are removed.

### Layer tree menu (`layer_management/layer_tree_menu.py`)

`capture_style_items` and `capture_publication_style_items` always snapshot
(the `for_close` flag goes away); the capture is wrapped in `busy_cursor()`.

## Data Model

No new persisted data. `RanaPublicationFileData` (or the download context's
per-layer result) gains the resolved Rana layer name for the open step.

QML naming:

| Where | Name |
|---|---|
| zip entry on upload | `get_qml_name_for_layer(rana_name)` |
| file open lookup (disk) | `get_qml_name_for_layer(rana_name)` |
| publication open lookup (zip) | `get_qml_name_for_layer(rana_name)`, then `{layer_in_file}.qml` |

## Flow

```mermaid
sequenceDiagram
    participant Menu as LayerTreeMenu
    participant Snap as SnapshotLayerSource
    participant Builder as VectorStyleBuilder
    participant BS as bridgestyle
    Menu ->> Snap: capture_layer_styles(layers) (busy cursor)
    Note over Snap: QML per layer written to temp dir — style frozen
    Menu ->> Menu: SyncDialog / version checks
    Builder ->> Snap: layers
    Snap ->> Snap: build_layer: new layer from source + QML, setName(rana_layer_name)
    Builder ->> Builder: qml entries get_qml_name_for_layer(layer.name())
    Builder ->> BS: convertGroup(rebuilt layers)
    BS ->> Builder: style.json keyed on Rana layer name
    Builder ->> Snap: discard()
```

## Out of Scope

- Handling style changes made while the upload runs (dirty flag cleared on
  completion) — separate ticket; the snapshot provides a clear baseline for it.
- Recovering file styles uploaded from panel-renamed layers or with unescaped
  special-character names; users re-sync once.
- Removing the unused `rana/layer_id` property on file refs.
- Rasters and WMS layers (not affected).

## Testing Notes

Unit tests:

- `rana_layer_name` for gpkg URIs, names with special characters, non-OGR layers
- name resolution in the publication download context (match, no match, no `meta`)
- `select_vector_qml` candidate order incl. `layer_in_file` fallback
- `build_layer` sets the Rana layer name for vectors and keeps rasters unchanged
- builder output: QML entry names and style.json layer names follow the Rana
  layer name, not the display name

Manual UI paths:

- Files: open a gpkg layer, rename it in the panel, change style, Sync style;
  check the web client and reopen in QGIS
- Files: same for a layer with spaces/special characters in its name
- Publications: open a layer whose publication name differs from the file layer
  name, change style, Sync style; check the web client and reopen
- Publications: rename the opened layer in the panel and sync
- Publications: open a layer with a style uploaded before this fix (fallback)
- Save on close: change a style, close the project/remove the group, accept sync
- Publication whose `layer_in_file` is missing from the descriptor: warning, not opened

## Resolved During Planning

- The resolved name reaches the open step via
  `PublicationFileDownloadContext.layer_name(file_data)`, next to the existing
  `style_path(file_data)`; no new dataclass field.
