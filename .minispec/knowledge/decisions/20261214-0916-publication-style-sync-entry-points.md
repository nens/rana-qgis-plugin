---
type: decision
id: 20261214-0916-publication-style-sync-entry-points
date: 2026-12-14
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/layer_management/layer_tree_menu.py
  - rana_qgis_plugin/loader.py
tags: [publications, styling, sync, layer-tree]
participants: [engineer, implementation-agent]
---

# Publication style sync is started from the layer panel only

## Context

Styles of opened publication layers must be syncable for a layer, a folder, a map,
a publication and several publications at once. Possible places to start the sync:
the layer panel context menu, the Browser publication items, or both.

## Options Considered

### Option A: Layer panel only
- ✅ Sync acts on what is open and dirty locally; the target is unambiguous
- ✅ Same model as file style sync (`layer_tree_menu.sync()`)
- ❌ No sync from the Browser

### Option B: Layer panel and Browser items
- ✅ Available from both panels
- ❌ Browser items show the latest version; opened layers may be from an older one, so
  the meaning of the action is unclear
- ❌ The Browser has to look up layer-tree state

## Decision

**Option A.** The context menu of publication layers and groups (folder, map,
publication, the `publications` root) offers style sync, including multi-select.

The sync entry point (in the loader) takes a list of publication layers and does not
depend on the layer-tree menu, so a Browser action ("Sync styles" on a publication
item, which collects the opened layers of that publication) can be added later
without changing the sync flow. Users are expected to ask for it.

## Consequences

- No Browser action in this feature.
- The loader API must be layer-based, not group-based.

## Updates

- 2026-12-14 (analysis): sync follows the file flow (capture → dialog → dispatch).
  Capture (`capture_publication_style_items`) takes publication layers; the loader
  takes the captured `StyleUploadItem`s. A Browser action would capture the opened
  layers of its publication and dispatch them. The context menu uses the selected
  nodes, including layer nodes.
