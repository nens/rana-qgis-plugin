---
type: decision
id: 20261204-1100-publication-layer-tree-placement
date: 2026-12-04
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/layer_management/layer_manager.py
  - rana_qgis_plugin/loader.py
tags: [publications, layer-tree, versioning]
participants: [engineer, implementation-agent]
---

# Publication layer-tree placement mirrors the Browser; last opened version is the sync base

## Context

Opened publication layers must mirror the Browser hierarchy. Style sync builds the new
version from the *opened* version
(`20261204-1010-publication-style-sync-base-version`), so layers of one publication
opened from different versions would make sync ambiguous.

## Options Considered

### Option A: One version per publication group, prompt on mismatch
- ✅ Unambiguous sync base
- ❌ Opening one layer may replace the whole opened publication
### Option B: Mixed versions, per-layer version refs
- ❌ A sync would create several versions reverting each other
### Option C: Legacy — no version check, last opened version wins
- ✅ No prompt flow; matches legacy
- ❌ Layers opened from older versions are synced into a version built on the newer one

## Decision

**Option C** (engineer, 2026-12-04: "do what legacy did"; revises the earlier choice
of Option A).

- The publication group stores the version of the most recent open
  (`rana/publication_version`); each open overwrites it. That version is the sync base.
- No mismatch prompt. Opening a node from a newer version adds/replaces it in the
  existing group.
- Because layers may stem from different versions, sync locates nodes by **name path**
  (map/folder/layer names, as legacy `find_publication_map_layer_from_tree`), not by
  index path. Layers whose name path is absent in the base version are skipped and
  reported.

Remaining bullets (tree, matching, re-open) still apply:

- Tree: `<project>/publications/<publication>/<map>/<folder…>/<layer>`; no extra
  file group (a publication layer is already a single sub-layer/raster/WMS layer).
- Groups are tagged and matched by path segment, using the Browser item path
  segments (`map:<map_id>`, `<index>:<name>`, see
  `20261130-1630-publication-item-paths`); the publication group additionally
  carries `rana/publication_id` and `rana/publication_version`.
- Re-opening an already open node replaces the layer (fresh download + style).

## Consequences

- After a successful style sync the publication group's version is bumped to the new
  version.

## Updates

- 2026-12-08: groups are identified by `PathSegment` keys and the node path is built
  from the keys, not from display names (`20261208-1000-publication-path-segments`).
  `rana/publication_version` is written on the publication group only; the map and
  folder groups below it carry none.
