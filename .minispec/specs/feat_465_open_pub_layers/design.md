---
feature: feat_465_open_pub_layers
status: planned
created: 2026-12-04
decisions:
  - 20261204-1000-publication-style-sync-target
  - 20261204-1010-publication-style-sync-base-version
  - 20261204-1020-publication-local-storage-layout
  - 20261204-1030-publication-always-redownload
  - 20261204-1040-publication-layer-modification-limits
  - 20261204-1050-publication-open-eligibility
  - 20261204-1100-publication-layer-tree-placement
  - 20261204-1110-publication-style-sync-integration
---

# Open Publication Layers Design

## Overview

Wire the placeholder "Open" actions of the publication Browser items
(`feat_4834_publication_items`) so that publication layers are added to the layer
panel in a hierarchy mirroring the Browser. Opened publication layers are read-only
for data, fixed in structure (no removal, rename, or move of individual nodes) and
fully stylable; style changes are synced back to the publication (new publication
version) via a context-menu action and the existing sync-on-close prompt.

Delivered in one PR, built in separate steps (see "Implementation steps").

## User Stories

- As a Rana user, I want to open a publication layer (double-click or "Open") so that
  I can view it in QGIS.
- As a Rana user, I want to open a whole publication, map or folder at once, so that
  the layer panel shows the same structure as the publication.
- As a publication author, I want to restyle opened layers and sync the styles to the
  publication, so that the publication shows the new styling.
- As a Rana user, I want to be warned about unsynced publication styles when closing
  the project or removing the publication, as for files.
- As a Rana user, I want the opened publication to stay structurally identical to the
  publication, because structural changes cannot be pushed back to Rana.

## Investigation: caching

Data is **always re-downloaded** (legacy and native file flow):
`BaseDownloader.download_file` (`workers/download.py:244`) always calls
`download_url`, which overwrites the target; no ETag/`last_modified`/descriptor
check. `last_modified` in QSettings is only used for upload conflict detection. Only
scenario results prompt "Download again / Continue / Cancel". Kept as is
(`../../knowledge/decisions/20261204-1030-publication-always-redownload.md`).

## Open eligibility

(`../../knowledge/decisions/20261204-1050-publication-open-eligibility.md`)

`publication_open_kind(layer, file) -> PublicationOpenKind | None`:

| Node | Kind | Open behaviour |
|---|---|---|
| vector + `layer_in_file` | `VECTOR_LAYER` | download, open that sub-layer (`path\|layername=`) |
| raster | `RASTER` | download, open raster |
| scenario + `layer_in_file` | `SCENARIO_WMS` | no download; WMS layer for the result whose descriptor `meta.layers[].code == layer_in_file` |
| everything else (incl. `threedi_schematisation`, vector without `layer_in_file`) | `None` | not openable |

- Layer item with file: "Open" listed; disabled + tooltip "Opening <data type> from a
  publication is not supported" when `None`; double-click is a no-op then.
- Layer item without file: no "Open" (unchanged).
- Map/folder/publication: "Open" enabled when any descendant is openable; bulk open
  skips the rest and reports how many were skipped.
- Bulk open: confirmation above 10 files, **no** hard limit.
- Future schematisations: new enum member + branch + handler delegating to the
  schematisation editor path; no item-class changes.

## Layer tree

(`../../knowledge/decisions/20261204-1100-publication-layer-tree-placement.md`)

```
<project>
└─ publications
   └─ <publication>     rana/publication_id, rana/publication_version
      └─ <map>          path segment "map:<map_id>"
         └─ <folder>    path segment "<index>:<name>"
            └─ <layer>  vector sub-layer | raster | WMS layer
```

- Groups found/created by tag + path segment (as `find_or_create_rana_groups`).
- Re-opening an open node replaces the layer.
- No version check (legacy): each open overwrites `rana/publication_version` on the
  publication group with the version shown in the Browser; that is the sync base.

## Restrictions

(`../../knowledge/decisions/20261204-1040-publication-layer-modification-limits.md`)

1. Data: vector layers `setReadOnly(True)`, applied by the plugin on open.
   Re-applying restrictions on project read is deferred until saving/reopening
   projects is supported.
2. Removal: `Removable` flag cleared on publication layers. A "Remove publication"
   layer-tree action on the top publication group runs the sync prompt, restores
   `Removable`, removes the group.
3. Rename (last steps): disable QGIS "Rename" in `contextMenuAboutToShow` for
   publication nodes; restore stored name on `nameChanged` (deferred, message-bar hint).
4. Move (last steps): viewport event filter rejects drag/drop involving publication
   nodes or targets; disable "Move to Top", "Move Out of Group", "Group Selected".

Known gaps: Python/plugin changes; QGIS inserting unrelated new layers into a
publication group as insertion point.

## Style sync

(`../../knowledge/decisions/20261204-1000-publication-style-sync-target.md`,
`../../knowledge/decisions/20261204-1010-publication-style-sync-base-version.md`,
`../../knowledge/decisions/20261204-1110-publication-style-sync-integration.md`)

- Style on open: publication style (`style_id`, `get_publication_style`) with
  fallback to the file descriptor `qml.zip` (existing `PublicationFileDownloadContext`).
- Tracking: `rana/style_dirty` via `attach_style_tracking` (split out of
  `attach_dirty_tracking`; no data tracking or data-sync state); badge
  via `IndicatorManager` (`has_unsynced_style` accepts publication refs via
  `is_publication_linked`; `is_rana_linked` stays file-only).
- Menu: "Sync style(s) to Rana" on publication layers and groups (vector/raster only);
  enabled when something below is style-dirty and the publication is not locked.
- Selection: `SyncDialog` with a "Publications" section; rows = layer nodes
  (`map / folder / layer`), grouped per publication.
- Close/removal prompt: one dialog for file and publication changes.
- Upload (`loader.upload_publication_styles`, `QgsTask`): per layer build `qml.zip`
  (existing `workers/styling.py` builders), `upload_publication_style` → `style_id`.
- Version transaction (main thread, after the task): fetch the publication group's
  version (`latest=False`), patch `style_id`s by node **name path** (legacy),
  `version = latest+1`, POST; on 409 ask whether to save on top of the newer
  version, then re-fetch latest and POST again. Only the name-path lookup and the
  step order come from legacy (`legacy/loader.py:1448-1486`); its shallow copy and
  stale-number retry loop are not ported.
- Partial success commits the successful uploads; failures reported, stay dirty.
- On success: clear `style_dirty` on synced layers; bump the publication group's
  version.
- Lock per publication: `sync_key(project_id, "publication:<id>")`.
- Accepted risk: publication changes made after opening are reverted by the new version.

## Data Model

`PublicationLayerRef` (frozen dataclass, layer custom properties, written after
`loadNamedStyle` as for `RanaLayerRef`):

| Field | Property | Source |
|---|---|---|
| project_id | `rana/project_id` | project |
| publication_id | `rana/publication_id` | publication |
| node_path | `rana/publication_node_path` | map/folder/layer names (legacy name-path lookup) |
| file_id | `rana/file_id` | version file |
| descriptor_id | `rana/descriptor_id` | version file |
| layer_in_file | `rana/layer_in_file` | layer node |

Groups: publication group carries `rana/project_id`, `rana/publication_id`,
`rana/publication_version`; all groups carry `rana/path_segment` and the publication
name (for rename restore).

Local storage: legacy layout `get_local_publication_file_path(slug, file_id,
publication_tree)` → `<cache>/<slug>/publications/<*tree>/<stem>/<name>`
(`../../knowledge/decisions/20261204-1020-publication-local-storage-layout.md`).

## Implementation steps (one PR)

See `tasks.md`. Order: eligibility → open pipeline → bulk open → style sync →
non-removable + "Remove publication" → rename guard → move guard.

## Manual test paths

- Browser: double-click leaf; Open on leaf, folder, map, publication; disabled Open
  tooltip on schematisation / vector without `layer_in_file`.
- Layer panel: hierarchy, edit toggle disabled, remove layer refused, Remove
  publication, re-open same / newer version (no prompt; added to the same group).
- Style edit → badge → Sync style(s) → new version visible on web; close project with
  dirty styles.
- Rename (F2, menu, properties) and drag/drop of publication nodes.

## Out of Scope

- Schematisations from publications (extension point only).
- Reusing cached downloads.
- Patching the latest version instead of the opened one.
- Pushing structural changes (rename/move/remove) to Rana.

## Open Questions

None. Resolved / deferred:

- Re-applying read-only / non-removable on project read: deferred until saving and
  reopening projects is supported.
- Identifying QGIS's built-in Rename / Move / Group actions, and checking that group
  removal is refused on every path (menu, Delete key): investigated when the
  corresponding restriction is implemented (see tasks).
