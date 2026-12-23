---
type: decision
id: 20261223-1500-derive-rana-layer-name-from-source-uri
date: 2026-12-23
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/workers/styling.py
  - rana_qgis_plugin/layer_management/layer_manager.py
tags: [styling, vector, metadata]
participants: [margriet, agent]
---

# Derive the Rana layer name from the layer's source URI

## Context

Style uploads must name vector layers (QML file names and style.json) by the
Rana layer name: the file descriptor's `meta.layers[].name`, which equals the
layer (table) name in the gpkg. The current code uses `layer.name()`, the
display name in the QGIS layer panel, which users can rename and which is the
publication layer name for publication layers.

Every QGIS layer has a display name (`layer.name()`) and a data source
(`layer.source()`, e.g. `/path/sewerage.gpkg|layername=pipes`). The
`layername=` part selects the table inside the gpkg and is not affected by
renaming the layer in the panel.

All Rana vector layers are opened through `open_vector_layer_from_file`,
which always writes `|layername=<name>`. With
[20261223-1445](20261223-1445-resolve-publication-layer-name-in-download-worker.md)
that name is the Rana layer name for both files and publications.

## Options Considered

### Option A: Derive from the source URI

`QgsProviderRegistry.instance().decodeUri("ogr", layer.source())["layerName"]`
in a single helper.

- ✅ No new metadata, nothing to keep in sync
- ✅ Works for layers in projects saved before this fix
- ✅ Survives save-on-close snapshots (`LayerStyleSnapshot.source`)
- ❌ Implicit invariant: Rana vector layers are opened with layername = Rana layer name

### Option B: `rana/layer_name` property plus URI fallback

- ✅ Explicit
- ❌ Two sources of truth for the same value

### Option C: `rana/layer_name` property only (as proposed in the issue)

- ❌ Layers in existing projects lack the property

## Decision

We chose **Option A**. No realistic case was found where a stored property and
the URI layername would differ; the only divergence (user runs "Change Data
Source") also invalidates the Rana ref itself and is out of scope. For layers
in older projects the URI is correct where a property would be missing.

## Consequences

### Positive

- ✅ Panel renames no longer affect style uploads
- ✅ No new custom properties

### Negative

- ⚠️ The invariant must be documented at `open_vector_layer_from_file` and the helper

### Neutral

- Rasters/WMS are unaffected: raster QML is named after the file stem and they
  do not go through `convertGroup`
- `rana/layer_id` on `RanaFileLayerRef` is written but never read; untouched here

## Code References

- Layer opening: `rana_qgis_plugin/layer_management/layer_manager.py:open_vector_layer_from_file()`
- Current misuse: `rana_qgis_plugin/workers/styling.py:VectorStyleBuilder.prepare()`, `_add_qgis_styling()`, `VectorStyleBuilderSingleLayer.layers`
