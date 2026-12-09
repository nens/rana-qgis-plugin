---
type: decision
id: 20261208-1000-publication-path-segments
date: 2026-12-08
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/utils/data_models.py
  - rana_qgis_plugin/layer_management/layer_manager.py
  - rana_qgis_plugin/data_items/publication_items.py
  - rana_qgis_plugin/workers/download.py
tags: [publications, layer-tree, cache]
participants: [engineer, implementation-agent]
---

# Publication groups are identified by a path segment key, not by name

## Context

A publication map can hold two folders with the same name, and two sibling maps can
share a name. Groups, the layer reference's node path and the local cache directory
were all built from display names, so such siblings merged into one group (layers of
the other replacing or mixing with the first) and shared one cache directory whose
style sidecars could overwrite each other.

The Browser already distinguishes them: map items use `map:<map_id>` and folder and
layer items `<index>:<name>` in their item path
(`20261130-1630-publication-item-paths`).

## Options Considered

### Option A: Keep names
- ✅ No change
- ❌ Same-named siblings merge; a real bug for publications

### Option B: `PathSegment(key, name)` with the Browser's keys
- ✅ Distinct siblings stay distinct; same values as the Browser path
- ✅ File groups are unaffected (`PathSegment.from_name`: key == name)
- ❌ A folder inserted or removed above a sibling in a newer publication version
  shifts the index, so re-opening creates a new group next to the old one

### Option C: Names plus a counter for duplicates (`foo`, `foo#2`)
- ✅ Unaffected by differently named siblings
- ❌ Still shifts when a same-named sibling is added before; not the Browser's key

## Decision

**Option B.** The key (`map:<map_id>`, `<index>:<name>`) is stored as
`rana/path_segment` and identifies the group among its siblings; the name is what the
layer panel shows. `RanaPublicationFileData.parent_segments` is a list of segments.

## Consequences

- `rana/publication_node_path` is built from the segment keys plus the layer's display
  name, e.g. `map:12/0:foo/Layer`. This amends `20261204-1100`, which located nodes by
  display-name path: style sync (feat_566) must resolve nodes by key path.
- The local cache path is built from the keys (see `20261208-1010`).
- The last part of the node path is still a display name, so two layers with the same
  name in one folder share a node path. Only relevant for sync (feat_566).
- Groups from before this change are not matched (project saving is not supported).

## Updates

- 2026-12-09: maps are keyed `<index>:<name>` instead of `map:<map_id>`, and the layer
  gets its own `<index>:<name>` segment, so the node path is built from keys only
  (`20261209-1410-publication-index-keys-and-layer-segment`). The cache path no longer
  uses the keys for data (`20261209-1349-publication-files-and-styling-storage`).
