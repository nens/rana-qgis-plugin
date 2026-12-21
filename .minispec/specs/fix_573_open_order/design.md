---
feature: fix_573_open_order
status: done
created: 2026-12-21
decisions:
  - 20261221-1500-layer-order-key-derived-from-intrinsic-data
  - 20261221-1510-insert-layers-and-groups-by-order-key
---

# Match Layer Panel Order to Datasource Order

## Overview

Layers opened from a Rana file or publication should appear in the layer
panel in the same order the datasource browser shows them, but today they
don't reliably. The cause: each opened file gets its own `DownloadTask`
(`loader.py:2625-2690`), and groups and layers are added to the tree inside
that task's completion callback — in whichever order the downloads finish,
not in browser order. Both group creation (`add_group_in_canonical_order`,
`layer_manager.py:188-213`, for anything other than `files`/`publications`)
and `add_layer_to_group` (`layer_manager.py:469-492`) append at the end,
with no notion of where a node belongs relative to its siblings.

Fix: give every Rana-created group and layer a stable **sibling order key**
— an `(int, str)` tuple that places it among the other children of its
parent group — derived from the same data the browser sorts by. Placement
then inserts a node before the first keyed sibling whose key is greater,
instead of always appending. Because the key is intrinsic to the item (a
name, or a position in a publication's own manifest) rather than a snapshot
of how many siblings currently exist, it stays correct when the datasource
changes — see 20261221-1500-layer-order-key-derived-from-intrinsic-data.

No downloads are made to run in order; see
20261221-1510-insert-layers-and-groups-by-order-key for the insertion
mechanism.

## Layer tree structure (what gets ordered where)

- **Files:** `parents` includes the file name
  (`loader.py:3447,3474,3494`), so every Rana file gets its *own group*.
  A folder group's children are therefore always groups (subfolders and
  file groups), never layers. Opening several files is ordered entirely by
  **group creation**. Layers only ever share a group with layers of the
  same file.
- **Schematisations:** the leaf group (`"<file> (#rev)"`) is created by
  the schematisation editor via `load_local_schematisation` and then
  adopted by Rana (`open_rana_schematisation`). It sits among file groups
  and sorts as a file. Its contents are out of scope.
- **Publications:** map and folder groups and layers *do* share parents,
  so groups and layers in a publication map/folder are compared against
  each other.

## Components

### Order key (always `(int, str)`)

Only the sibling-local key is stored: siblings already share their parent
path, so a full-path tuple would add nothing. Every key has the same shape,
so comparing any two keys never raises `TypeError`.

| Node | Key | Source |
|---|---|---|
| Project group | `(0, project_name.lower())` | — |
| `files` / `publications` group | `(0, "files")` / `(1, "publications")` | replaces `_CANONICAL_GROUP_ORDER` |
| Folder group | `(0, name.lower())` | `setSortKey("0:…")`, `file_items.py:84` |
| File group | `(1, file_name.lower())` | `setSortKey("1:…")`, `file_items.py:351` |
| Schematisation group | `(1, group_name.lower())`; the group name starts with the file name, so it sorts like the file | — |
| Layer/table inside a file group | `(0, layer_name.lower())` | browser sorts unkeyed children by name (see below) |
| Publication group | `(0, publication_name.lower())` | `publication_items.py:400` |
| Publication map/folder group, publication layer | `(index, name.lower())` parsed from `PathSegment.key` `"{index}:{name}"` | `publication_items.py:314,611` |

Layers and tables inside one vector file are shown in the browser by
name, not in descriptor order: their data items don't call
`setSortKey()`, so `QgsDataItem::sortKey()` falls back to `name()`, and
`QgsBrowserProxyModel` sorts by that key, case-insensitively. No position
index is needed for them.

### Storing the key

- Serialized as JSON into the custom property `rana/order_key` on every
  Rana-created group and layer. The `rana/` prefix is already stripped
  from QML (`utils/qgis.py:155`), so the key never ends up in a shared
  style.

### Insertion

- One pure function: given the sibling keys (`None` for siblings without
  `rana/order_key`) and a new key, return the index before the first keyed
  sibling with a greater key, else the end. Unkeyed siblings (user-added
  layers or groups) are skipped when comparing and are never moved.
- `add_layer_to_group(layer, group, order_key)` takes a required key,
  stores it and inserts by it. A layer being replaced (same name + source)
  is removed and re-inserted through the same path. `open_vector_layer_from_file`
  passes the key through, since it calls `add_layer_to_group` after loading
  the style (which wipes custom properties).
- `find_or_create_group` finds or creates one child group and, when it
  creates it, inserts it with the same insertion function and stores its key.
  `find_or_create_rana_file_group` and `find_or_create_publication_groups`
  each walk their own path and compute the key per segment, so there is no
  generic multi-segment walker. `find_or_create_rana_file_group` computes
  the keys: folders `0`, the leaf `1` when it is a file or schematisation
  (`leaf_is_file`). `find_or_create_publication_groups` parses the segment
  keys and uses `project_id` alone as identity for the shared project and
  `publications` groups. `add_group_in_canonical_order` and
  `_CANONICAL_GROUP_ORDER` are removed: `files`/`publications` ordering is
  covered by their keys.
- Schematisations: the schematisation editor always removes an existing
  group for the same gpkg or name and appends a fresh one, so a pre-created
  leaf would not be reused. The group also cannot be moved afterwards:
  detaching a group makes `QgsLayerTreeRegistryBridge` queue the removal of
  its layers from the project. Instead the editor takes a plain
  `group_index` (`load_schematisation(..., group_index=)`) and creates the
  group at that index, after its own removal of the old group.
  `open_rana_schematisation` pre-creates the folder path (keyed as folders)
  and computes the index from the sibling keys, leaving out the group the
  editor is about to remove. `load_local_schematisation` passes only the
  parameters the installed editor supports and warns when any of
  `parents`, `group_name` or `group_index` is unsupported.

### Out of scope

- `add_layer_to_qgs_project` (`layer_manager.py:495-500`), used only by
  the simulation wizard (`simulation_wizard.py:5105,5116`).
- Anything inside a schematisation group.
- Downloads continue to run in parallel; only final placement is fixed.
- Groups and layers created before this change: they have no key and are
  treated like user-added nodes.
- Mixing publication versions: opening from a publication always uses one
  version with fixed content (a future ticket enforces this), so a
  replaced publication layer never changes its key.
- The Browser compared publication sort keys as strings, so `"10:x"`
  displayed before `"2:x"`. Its sort key is now zero-padded
  (`publication_sort_key`), so it follows the publication's order like the
  panel, whose comparison parses the index as a number.

## Edge Cases

- **Downloads finish out of order:** resolved by comparing keys, not
  arrival order.
- **Only a subset of a folder's files is opened:** keys are names/manifest
  positions, not a dense 0..n sequence, so gaps are fine.
- **A new file appears in the datasource between sessions:** no other
  item's key changes.
- **A user-added layer or group sits between Rana nodes:** unkeyed,
  skipped, never moved.
- **A folder contains both subfolders and files:** folder groups `(0, …)`
  sort before file groups `(1, …)`.
- **A publication map contains both folders and layers:** they share one
  index sequence and are ordered by it.
- **A user drags a Rana node into another group:** its key still has the
  same `(int, str)` shape, so comparison never fails. The resulting
  position among foreign siblings is arbitrary but stable.

## Manual Testing

- Multi-select several files of different sizes (so download completion
  order varies) and open them; panel order should match the browser.
- Open a whole folder, and a folder containing both files and subfolders.
- Open a schematisation in a folder that also has files opened; its group
  should sit among the file groups in browser order.
- Open several publications, and one publication map with folders and
  layers mixed.
- Open a multi-layer vector file (e.g. GPKG) with layers/tables selected
  in non-alphabetical order.
- Open files from a project that already has publications open (and vice
  versa); `files` stays above `publications`.
- Re-open a layer that's already present.
- Add a layer manually between two Rana-opened layers, then open more
  Rana layers into the same group; the manual layer should not move.

## Open Questions

- None. The schematisation editor needs the `group_index` parameter, which
  is on its unreleased branch `feat_452_support_rdc_layer_management`; older
  editors append the group at the end and the plugin warns.
