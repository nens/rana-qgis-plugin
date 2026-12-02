---
feature: feat_4834_publication_items
status: planned
created: 2026-11-30
ticket: https://github.com/nens/rana/issues/4834
decisions:
  - 20261130-1535-publication-fetch-strategy
  - 20261130-1540-publication-layer-kinds
  - 20261130-1550-publication-item-classes
  - 20261130-1600-publication-refresh-scope
  - 20261130-1610-publication-placeholder-actions
  - 20261130-1630-publication-item-paths
  - 20261130-1635-data-item-modules
---

# Publication Browser Items Design

## Overview

Each Rana project in the QGIS Browser gets a "Publications" container next to
"Files". It lists the project's publications; each publication shows the maps,
folders and layers of its **latest** version, mirroring how files are shown.
Refresh works on request and on QGIS focus-regain. Open/info actions are present
as placeholders that show a "not available yet" notice.

Ticket scope:
- Data items: publications root, publication, map, folder, layer
- Refresh on request and on QGIS refocus
- Context menus (see table below); "not wired" actions are placeholders

## User Stories

- As a Rana user, I want to see a project's publications in the QGIS Browser so that
  I can find them without leaving QGIS.
- As a Rana user, I want to expand a publication to see its maps, folders and layers
  (as authored on the web) so that I know what it contains.
- As a Rana user, I want to refresh publications (manually, or by returning to QGIS)
  so that changes made on the web show up.
- As a Rana user, I want to create a publication or open one on the web from the
  Browser context menu.

## Commits

1. **Move file data items into file_items module** (behaviour-neutral;
   `../../knowledge/decisions/20261130-1635-data-item-modules.md`)
   - New `data_items/file_items.py` with `RanaFileFolderDataItem` (renamed from
     `RanaFolderDataItem`), `RanaFilesDataItem`, `RanaFileDataItem`,
     `RanaFileLayerDataItem` (renamed from `RanaLayerDataItem`)
   - Remove `folder_item.py`, `file_item.py`, `layer_item.py`; drop the function-local
     import workaround in the layer item
   - `table_item.py` / `RanaTableDataItem` unchanged
   - Update imports in `project_item.py`, `gui_provider.py`, `table_item.py`, tests,
     e2e tests (`test_datasource.py`, `test_file_history.py`, `test_layer_sync.py`) and
     module/class references in `doc/`;
     merge `test_folder_item.py` + `test_file_item.py` into `test_file_items.py`
2. **Publication items** (this design), including `doc/rana_datasource.md` update

## Components

All in `rana_qgis_plugin/data_items/publication_items.py`.

### RanaPublicationsDataItem
Container under the project, sibling of Files (Files sorts first). `Fertile`,
`Collapse`, `RefreshChildrenWhenItemIsRefreshed`. `createChildren` calls
`get_project_publications(project_id)` and returns publication items sorted by name.

### RanaPublicationDataItem
`Fertile`, `Collapse` (no `RefreshChildrenWhenItemIsRefreshed`). `createChildren`:
1. `get_publication_version_details(id, latest=True)` (version selection held in one
   place, default latest; `../../knowledge/decisions/20261130-1535-publication-fetch-strategy.md`)
2. `get_publication_version_files(id, version["version"])` → map of `file.id → file`;
   a layer's file is `files_by_id.get(layer["file_path"])` (as in legacy
   `MapCollector.collect_map_data`)
3. Builds the **entire** subtree eagerly: one folder item per map, recursively folder
   and layer items from `layers[]` in API order.

`equal()` keeps a publication if, for an already populated item, the newest
version number (`latest_version`, fetched cheaply by the publications root in
its background `createChildren()` via `get_latest_publication_version_number`,
i.e. the versions list with `limit=1`, `order_by=-version`) still matches the
version used to build it. `equal()` does no I/O (it runs on the GUI thread) and
is symmetric, because QGIS calls it in both directions during a refresh.
Unpopulated items have nothing built to go stale, so they're always kept. A
name-only change updates the displayed name in place instead of forcing a
rebuild. A publication whose content actually changed on the web is replaced as
a whole on refresh. If the last build failed (including "no published
version"), the item is always replaced to retry. If `latest_version` is unknown
(the cheap fetch failed), the existing item is kept rather than wiped over a
transient error. Its Refresh action does `depopulate()` + `refresh()` (full
rebuild).

### RanaPublicationFolderDataItem (maps and folders)
Not `Fertile`; receives its children at construction and is `Populated`. One
module-level builder turns a `layers[]` list (+ file map) into child items and is used
for both maps and folders. Keeps API order via sort key. No `equal()` override (contents are never merged).
Icon: `dir_icon`, created lazily in `icon()` (GUI thread), as `RanaFileFolderDataItem` does.

### RanaPublicationLayerDataItem
Leaf. Holds the layer entry and the resolved file dict (or `None`).
- File found: `setIconName(get_file_icon_name(file["data_type"]))`; "Open" action
- File missing: `setIconName("mIconWarning.svg")`, tooltip "File not found", **no**
  "Open" action (`../../knowledge/decisions/20261130-1540-publication-layer-kinds.md`)

`createChildren` runs off the GUI thread, so items only set icon *names* or create
`QIcon`s lazily in `icon()`.


## Context menus

| Item | Actions |
|---|---|
| Publications root | Create publication (web), Refresh |
| Publication | Publication info\*, Open in Rana (web), Open\*, Refresh |
| Map / folder | Open\* |
| Layer | Open\* (only when the file exists; double-click does the same as Open) |

\* Placeholder: enabled; triggers
`loader.communication.bar_info("<action> is not available yet")`
(`../../knowledge/decisions/20261130-1610-publication-placeholder-actions.md`).

Refresh deliberately only on root and publication, deviating from the ticket text
("all non-leaf items"); mention in the PR.

New `FileAction` members: "Create publication", "Publication info".
Reused: `OPEN_IN_QGIS` ("Open", also on maps and folders, as in the files tree), `OPEN_IN_BROWSER`, `REFRESH`.

Web links (from legacy):
- Create: `{base_url}/{tenant}/projects/{slug}?tab=3&creating=true`
- Open: `{base_url}/{tenant}/projects/{slug}?tab=3&publication={id}`

## Data Model

From the Rana OpenAPI spec:
- Publication list item: `id`, `name`, `updated_at`, `published_version`, ...
- `PublicationVersionRead`: `version` (int), `maps[]`
- `PublicationMap`: `map_id` (int, stable across versions), `name`, `layers[]`
- `Folder-Output`: `type="folder"`, `name`, `layers[]`
- `Layer-Output`: `type="layer"`, `name`, `file_path`, `layer_in_file`, ...
- Version files item: `file` with `id`, `data_type`, `descriptor_id`, `descriptor`, ...

## Item paths

(`../../knowledge/decisions/20261130-1630-publication-item-paths.md`)
- Root: `<project path>/publications`
- Publication: `<root>/<publication id>`
- Map: `<publication>/map:<map_id>`
- Folder / layer: `<parent>/<index>:<name>` (name via `QgsDataItem.pathComponent()`)

Unique by construction; safe because publication contents are rebuilt, never merged.

## Error handling

Same pattern as `RanaFileFolderDataItem.createChildren`:
- `NetworkUnavailableError` → `QgsErrorItem("No connection to Rana")` +
  `error_signals.connection_lost`
- `RanaFetchError` on list → `QgsErrorItem("Failed to load publications")` +
  `fetch_error_occurred`
- `RanaFetchError` with `status_code == 404` on latest version → info item "No
  published version" (no signal). Any other `RanaFetchError` on latest version →
  `QgsErrorItem("Failed to load publication")` + `fetch_error_occurred` (legacy
  treated every failure as "empty", hiding real errors)
- `RanaFetchError` on version files → `QgsErrorItem("Failed to load publication")` +
  `fetch_error_occurred`

## Refresh

(`../../knowledge/decisions/20261130-1600-publication-refresh-scope.md`)
- Focus-regain (no new code): root refresh cascades to the publications root, which
  re-fetches the list. Publications that are populated and whose latest version no
  longer matches their built version are replaced and collapse (one extra version
  check per publication, made in the background); a build that previously failed (including "no
  published version") is also always replaced, to retry. A name-only change
  updates the displayed name in place without a rebuild. Unpopulated or otherwise
  unchanged ones are untouched.
- Manual on publications root: `refresh()` (same rule).
- Manual on publication: `depopulate()` + `refresh()` → full rebuild.

## Out of scope

Wiring open / open all / open all maps / publication info; style save-back to
publications; descriptor validation of `layer_in_file`; background polling; filters;
version selection; non-file layer types; multi-select of publication items (menu is
empty for such selections).

## Testing

Unit tests (`tests/data_items/`):
- Subtree builder: maps/folders/layers in API order, duplicate sibling names get
  unique paths, missing file → missing kind
- Publication `equal()` detects name/`updated_at` change
- Error paths produce the expected error/info items
- Layer "Open" only offered when the file exists

No e2e tests for this ticket (decided: unit tests + manual check suffice).

Manual UI paths:
- Browser → Rana → tenant → project → Publications: list, expand publication, maps,
  folders, layers, icons, missing-file tooltip
- Context menus on each item type; placeholder actions show message-bar notice;
  web links open the right page
- Edit a publication on the web, switch away from QGIS and back → that publication
  is replaced (collapsed) and shows new content; unchanged publications stay expanded
- Manual Refresh on publication → contents rebuilt; on root → list updated
- Network off → error items
- Files tree still works after the move/rename commit (expand, open layer, multi-select)

## Open Questions

- Can a publication exist without any version, and what does `versions/latest`
  return then? (Not verifiable without credentials; handled defensively.)
- `published_version` vs latest: always latest for now; selection may come later.
- Resolved: there is no reliable "changed" field on the publication list item.
  `published_version` and `updated_at` both have spec-level caveats (see the
  amendment below). `equal()` instead compares the newest version number (fetched in the
  root's background `createChildren()`) to the version the existing tree was
  built from, but only when the existing item is already populated.
- Possible later: a "changed on Rana" marker instead of replacing (needs an icon).
- Opening (follow-up): version files already include `descriptor.layers`, which may
  allow validating `layer_in_file` without extra descriptor calls.
