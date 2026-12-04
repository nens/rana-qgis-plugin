---
type: decision
id: 20261204-1040-publication-layer-modification-limits
date: 2026-12-04
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/layer_management/layer_manager.py
  - rana_qgis_plugin/layer_management/layer_tree_menu.py
  - rana_qgis_plugin/rana_qgis_plugin.py
tags: [publications, layer-tree, read-only]
participants: [engineer, implementation-agent]
---

# Opened publication layers: read-only data, fixed structure, removable only as a whole

## Context

The Rana Desktop Client cannot push structural changes (renames, moves, removals) of
a publication back to Rana. If the user changes the layer-panel structure, it no
longer matches the publication (remote and Browser), which is confusing. Style
sync itself does not depend on the tree structure (refs live on the layer).

QGIS facts:
- `QgsVectorLayer.setReadOnly(True)` blocks editing; rasters are not editable in QGIS.
- `QgsMapLayer.LayerFlag.Removable` cleared = "Required layer"; persisted in the
  project; QGIS refuses removal of such layers (and groups containing them).
- `QgsLayerTreeModel` only has model-wide rename/reorder flags; the `embedded`
  custom property would block drags but changes project serialisation (rejected).

## Options Considered

### Option A: Data read-only only
- ✅ Robust, minimal
- ❌ Panel structure can drift from the publication

### Option B: Layered protection (chosen)
- ✅ Covers the normal UI paths for all modifications
- ❌ Rename/move protection rely on QGIS internals (action identification,
  drag/drop events); API/plugin changes not covered

## Decision

**Option B**, in this priority order:

1. **Data:** vector layers `setReadOnly(True)` on open (minimum requirement).
2. **Removal:** clear `Removable` on publication layers. Exit path: a
   "Remove publication" action on the top publication group only; it runs the
   style sync prompt, restores `Removable`, and removes the group. Maps, folders and
   layers cannot be removed individually.
3. **Rename** (end of task list): disable QGIS "Rename" menu entry for publication
   nodes via `contextMenuAboutToShow`; safety net restores the stored name on
   `nameChanged` (deferred, with message-bar hint).
4. **Move** (end of task list): event filter on the layer-tree viewport rejects
   drag/drop when the selection contains publication nodes or the drop target is
   inside a publication group; disable "Move to Top", "Move Out of Group",
   "Group Selected" for publication nodes.

Items 3 and 4 start with a feasibility check; fall back to fewer guarantees if fragile.

## Consequences

- Read-only and non-removable are applied by the plugin on open. Re-applying them on
  project read is deferred until saving/reopening projects is supported (related to
  KI-008 of feat_470_file_sync).
- Identifying QGIS's built-in Rename / Move / Group actions, and checking that group
  removal is refused on every path, are investigated when those steps are implemented.
- Known gaps: modifications via Python/plugins; QGIS inserting unrelated new layers
  into a publication group when it is the current insertion point.
- Because individual removal is blocked, the per-layer removal sync prompt is only
  reached through "Remove publication" and project close.
