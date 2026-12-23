---
type: decision
id: 20261218-0813-layer-id-from-descriptor-at-open
date: 2026-12-18
status: superseded
supersedes: null
superseded_by: 20261223-1445-resolve-publication-layer-name-in-download-worker
impacts:
  - rana_qgis_plugin/layer_management/layer_manager.py
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/workers/download.py
tags: [styling, vector, descriptor, metadata]
participants: [margriet, ai]
---

# Obtain the descriptor layer id at open time and store it on the layer

## Context

Vector styles (QML names in `qml.zip`, layers in `style.json`) must be keyed by
the file descriptor's `layers[].id`, not by `layer.name()` in the layer panel
(issue #587; rana#5547, rana-qgis-plugin#577). For vector files, descriptor
`layers[].name` equals the OGR layer name and the publication `layer_in_file`;
`layers[].id` is a server-sanitised version of that name. Only the descriptor
maps one to the other. Today only single-layer file opens store the id
(`rana/layer_id`); whole-file opens and publication layers do not.

## Options Considered

### Option 1: Read the descriptor at open, store `rana/layer_id` on every vector layer

- ✅ Server is the single source of truth; no drift
- ✅ Reuses existing `rana/layer_id` key; open and upload both read it from the layer
- ❌ One extra descriptor GET for whole-file and publication opens

### Option 2: Replicate the server's sanitisation client-side

- ✅ No extra requests
- ❌ Silently breaks if the server rule changes (the class of bug being fixed)

### Option 3: Look up the id at upload time

- ✅ Opening unchanged
- ❌ Network call during main-thread `prepare`; opening still needs the id to find `<id>.qml`

## Decision

We chose **Option 1** because the id is needed both on open (to pick the QML)
and on upload, and the descriptor is the only authoritative mapping.

## Consequences

### Positive

- ✅ Style naming independent of layer-panel names
- ✅ No network during style sync

### Negative

- ⚠️ Extra descriptor fetch on open of whole vector files and publication layers
- ⚠️ Layers opened before this change carry no id (see fallback decision)

## Code References

- Existing key: `RanaFileLayerRef.layer_id` (`layer_management/layer_manager.py`)
- Single-layer open: `Loader.open_layer` (`loader.py`)

## Related Decisions

- `20260805-1204-vector-layers-expansion` (descriptor `layers` already used for Browser children)

## Notes

The Rana OpenAPI describes `layer_in_file` as "Layer ID as defined in the file
descriptor"; in practice it holds the name. Matching descriptor layers to
`layer_in_file` is done by name.
