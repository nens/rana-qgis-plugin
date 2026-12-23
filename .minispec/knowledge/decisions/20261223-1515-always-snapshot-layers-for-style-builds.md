---
type: decision
id: 20261223-1515-always-snapshot-layers-for-style-builds
date: 2026-12-23
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/workers/style_layers.py
  - rana_qgis_plugin/workers/styling.py
  - rana_qgis_plugin/layer_management/layer_tree_menu.py
tags: [styling, bridgestyle, snapshot]
participants: [margriet, agent]
---

# Always snapshot layers for style builds and name the rebuilt layers after the Rana layer name

## Context

bridgestyle's `convertGroup` looks layers up by the dict keys passed in, but
`togeostyler.convert` reads `layer.name()` internally. To get the Rana layer
name (see [20261223-1500](20261223-1500-derive-rana-layer-name-from-source-uri.md))
into style.json, the layer object handed to bridgestyle must carry that name.

Two layer sources exist: `LiveLayerSource` (on-demand sync, live project
layers) and `SnapshotLayerSource` (save on close, layers rebuilt from a QML
snapshot in `build_layer`).

A related ticket concerns styles changing while a sync is in progress. With
`LiveLayerSource`, styling is read at prepare time, after the sync dialog and
(for publications) after network calls, not at the moment the user clicks Sync.

## Options Considered

### A: Clone and rename in the builder

- ✅ Single place
- ❌ Snapshot layers are cloned a second time

### B: Temporarily rename live layers

- ❌ Fires `nameChanged`, marks project dirty, risk of leaving wrong names

### C: Rewrite style.json afterwards

- ❌ Fragile, depends on bridgestyle output structure

### D: Rename in each LayerSource

- ✅ No double copy
- ❌ Two code paths, naming logic in two places

### E: Always snapshot, rename in `build_layer`

On-demand sync also uses `capture_layer_styles`; `LiveLayerSource` is removed.
`build_layer` names vector layers after the Rana layer name.

- ✅ One code path for both triggers, already exercised by save on close
- ✅ Naming in one place; builder just uses `layer.name()`
- ✅ Style is frozen at the moment the user clicks Sync
- ❌ On-demand sync does a QML round-trip via disk (cheap)

## Decision

We chose **E**. It removes a class and the `for_close` branching, puts the
renaming in one place, and guarantees by construction that the uploaded style
is the style at capture time. The capture is wrapped in `busy_cursor()` for
feedback (it is synchronous on the main thread, so the cursor is feedback, not
protection).

## Consequences

### Positive

- ✅ Style changes after clicking Sync cannot leak into the upload
- ✅ The builder needs no name filtering: `VectorStyleBuilderSingleLayer` is
  removed, since publication items already contain exactly one layer

### Negative

- ⚠️ Rebuilding opens a second OGR handle per layer; `discard()` must keep releasing it promptly (Windows file locks)

### Neutral

- Rasters keep their snapshot display name; raster QML is named after the file stem
- Handling style changes made during the background upload (dirty flag cleared
  on completion) remains out of scope; the snapshot gives a clear baseline for that follow-up

## Code References

- `rana_qgis_plugin/workers/style_layers.py:build_layer()`, `capture_layer_styles()`, `LiveLayerSource`
- `rana_qgis_plugin/layer_management/layer_tree_menu.py:capture_style_items()`, `capture_publication_style_items()`
- bridgestyle `qgis/togeostyler.py` uses `layer.name()`
