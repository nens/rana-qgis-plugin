---
type: decision
id: 20261209-1410-publication-index-keys-and-layer-segment
date: 2026-12-09
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
  - rana_qgis_plugin/utils/data_models.py
  - rana_qgis_plugin/layer_management/layer_manager.py
tags: [publications, layer-tree, styling]
participants: [engineer, implementation-agent]
---

# Publication maps and layers are keyed by `<index>:<name>`; style path = node path

## Context

`20261209-1349` stores one QML per publication layer under `styling/`, named by
position. The existing `PathSegment` keys (`20261208-1000`) cannot produce that path:
maps use `map:<map_id>` and the layer itself has no segment (the node path ends in its
display name).

## Options Considered

### Option A: Separate style-path field on the publication layer data
- ✅ Layer-tree keys unchanged
- ❌ A second naming scheme next to the keys

### Option B: Index keys for maps too, plus a segment for the layer; style path from keys
- ✅ One key rule for maps, folders and layers
- ✅ Sibling layers with the same name get distinct node paths (gap in `20261208-1000`)
- ❌ Map groups no longer match after maps are reordered (a new publication version,
  after which maps are cleaned out anyway)

Within B, style file names either use the sanitized keys (`0_Overview/1_Base/0_DEM.qml`)
or `<name>_<index>` (needs the index stored separately or the key parsed).

## Decision

**Option B, with the sanitized keys as file names.**

- Map key: `<index>:<name>` (index in `version["maps"]`), like folders. The map Browser
  item path uses the same key instead of `map:<map_id>`, so Browser paths and keys stay
  identical (`20261130-1630`).
- The layer gets its own `PathSegment` `<index>:<name>` (index in the parent's
  `layers`). `rana/publication_node_path` is built from keys only.
- Style path: `styling/<node path keys>.qml`, each part through `sanitize_path_segment`,
  e.g. `styling/0_Overview/1_Base/0_DEM.qml`.

## Consequences

- Amends `20261208-1000` (map key, layer segment) and `20261209-1349` (style naming).
- Layer groups/layers opened before this change are not matched.
