---
type: decision
id: 20261130-1550-publication-item-classes
date: 2026-11-30
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/file_items.py
  - rana_qgis_plugin/data_items/gui_provider.py
  - tests/data_items/test_gui_provider.py
  - e2e/
  - rana_qgis_plugin/data_items/publication_items.py
tags: [browser, publications, data-items, naming]
participants: [engineer, implementation-agent]
---

# Dedicated publication item classes; rename RanaLayerDataItem to RanaFileLayerDataItem

## Context

The ticket asks whether the existing file and layer items can be reused for
publications. `RanaFileDataItem` carries file-only children (descriptor layers/tables)
and actions (delete, rename, history, info). `RanaLayerDataItem` is identified by
`descriptor_id` + `layer_id` and its `handleDoubleClick` requires a
`RanaFileDataItem` parent. A publication layer is identified by a publication file
dict (possibly missing) + `layer_in_file` + `style_id` + a kind
(see `20261130-1540-publication-layer-kinds`).

## Options Considered

### Option A: New publication leaf class, reuse helpers only
- ✅ Clear semantics, no accidental file actions
- ✅ Reuses `get_file_icon_name`, `FileAction` labels
- ❌ Some boilerplate similar to the file layer item

### Option B: Subclass `RanaLayerDataItem`
- ❌ Overrides constructor, actions and double-click: inheritance without benefit

### Option C: Generalise `RanaLayerDataItem`
- ❌ Mixes two unrelated sources behind conditionals; touches working code

## Decision

**Option A**, plus naming symmetry between the files and publications sides:

| Files side | Publications side |
|---|---|
| `RanaFilesDataItem` | `RanaPublicationsDataItem` |
| — | `RanaPublicationDataItem` |
| `RanaFolderDataItem` → `RanaFileFolderDataItem` | `RanaPublicationFolderDataItem` (used for maps and folders) |
| `RanaLayerDataItem` → `RanaFileLayerDataItem` | `RanaPublicationLayerDataItem` |

`RanaLayerDataItem` is renamed to `RanaFileLayerDataItem` to make the two layer kinds
explicit. Maps use `RanaPublicationFolderDataItem` too: both are containers built from a
`layers[]` list with the same "Open all" action; only the path segment differs (see
`20261130-1630-publication-item-paths`). A dedicated map class can be split off when
map-specific behaviour (e.g. `study_area`, map-level layer groups) arrives.

`RanaTableDataItem` is not renamed: it remains its own special item.

A shared layer base class may be introduced later once "open" is wired for
publication layers and real overlap is visible; not now.

## Consequences

- Mechanical rename of `RanaLayerDataItem` → `RanaFileLayerDataItem` and
  `RanaFolderDataItem` → `RanaFileFolderDataItem`, done together with the move into
  `file_items.py` (`20261130-1635-data-item-modules`); references in
  `gui_provider.py`, unit tests and e2e tests are updated accordingly.
- Publication items are not in the multi-select whitelist of `classify_selection`, so
  multi-selections including them resolve to `INVALID_MULTI` (empty menu). Acceptable
  while publication open actions are not wired.
