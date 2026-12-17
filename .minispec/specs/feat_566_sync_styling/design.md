---
feature: feat_566_sync_styling
status: planned
created: 2026-12-14
decisions:
  - 20261214-0916-publication-style-sync-entry-points
  - 20261214-0925-publication-opened-version-is-group-stamp (superseded)
  - 20261217-1000-publication-opened-version-is-layer-stamp
  - 20261214-0940-publication-style-sync-conflicts
  - 20261214-0955-publication-style-sync-post-state
  - 20261214-1010-publication-styles-in-sync-dialog
  - 20261214-1020-publication-style-sync-flow-and-dirty-tracking
---

# Publication Style Sync Design

## Overview

Opened publication layers (feat_565) can be restyled in QGIS. This feature marks them
dirty when their style changes, shows the dirty badge, and syncs their styles to Rana
for a layer, folder, map, publication or several publications. Syncing a publication
uploads the styles and creates a new publication version built from the opened
version. A newer version on Rana is never overwritten silently: the user chooses
Overwrite or Cancel per publication. Sync is started from the layer panel and offered
automatically when dirty publication layers are removed or the project is closed.

Delivered in one PR, built in three slices (S1–S3, see "Implementation slices").

## User Stories

- As a Rana user, I want to see which publication layers have unsynced style changes,
  so that I know what still needs syncing.
- As a Rana user, I want to sync the styles of a layer, folder, map, publication or
  several publications from the layer panel, so that others see my styling.
- As a Rana user, I want to be warned when someone published a newer version since I
  opened the publication, and choose to overwrite it or cancel.
- As a Rana user, I want to be asked to sync dirty publication styles when I remove
  those layers or close the project, so that I do not lose my styling.
- As a Rana user, I want layers whose style I did not sync to stay marked dirty after
  a sync of other layers.

## Investigation: legacy

`legacy/loader.py:1420-1486` (`save_styles_from_publication`, `on_publication_style_done`):
uploads one QML per layer to `POST .../version/{v}/styles` (returns a style id), copies
the version JSON, sets `style_id` on nodes matched by name path, then posts
`version = latest + 1` to `POST .../versions`. Flaws, not reproduced:

- builds on the *latest* version, never compares with the opened one, so it silently
  includes (and does not warn about) changes made in between;
- on 409 the retry re-posts the same number (endless conflict);
- stores no link in the QGIS project; the worker class it uses no longer exists.

API (Rana spec): no optimistic-concurrency field and no conflict-check endpoint;
`POST versions` returns 409 "Conflict" with a `PublicationVersionConflict` detail
(`version`, `created_at`, `created_by_id`, `created_by_name`), used as-is for the
conflict prompt; `GET versions/latest` (`{version}` accepts `latest`) gives
`version/created_at/creator` and is the only way to see a conflict before uploading.
`POST .../version/{v}/styles` returns 201 with the style id as a plain string. Style ids
(`https://www.ranawaterintelligence.com/v1-alpha/openapi.json`): on `Layer-Output`
(read) the top-level `style_id`/`min_max` are `deprecated`, `readOnly`, "Use
properties.style_id instead"; `Layer-Input` (used by `MapCreate` in `POST versions`)
has no top-level `style_id`/`min_max`, only `properties` (`GenericLayerProperties` or
`RasterLayerProperties`, both with `style_id`; raster also `min_max`). So the style id
is written as `properties.style_id`. Legacy (`legacy/loader.py:1459`, via the
name-based `find_publication_map_layer_from_tree`, `utils/generic.py:124`) sets only
the top-level `style_id` and posts `maps` unchanged, so `properties.style_id` keeps the
old id; not reproduced. Opening reads the deprecated top-level field
(`publication_items.py:205`); it moves to `properties.style_id` in S2, so reading and
writing use the same field. Only maps have a stable id (`map_id`); folders and
layers are matched by our index keys.

## Design

### Entry points (`20261214-0916`)

- Layer panel context menu on publication layers and groups (folder, map,
  publication, the `publications` root), including multi-select: "Sync style(s) to
  Rana", unavailable when nothing selected is dirty or a selected publication is
  syncing. Layers are never edit-locked during a sync.
- Capture takes publication layers, not groups, and the loader takes the captured
  items, so a Browser action on the publication item can be added later.
- Context menu: the menu uses the selected nodes (`selectedNodes()`), not only
  `currentNode()`, and handles layer nodes too. File sync actions are unchanged.

### Opened version (`20261217-1000`, supersedes `20261214-0925`)

- Each publication layer's `rana/publication_version` is the opened (base) version.
  It is stamped on open (`stamp_publication_version`) and read per layer
  (`opened_publication_version(layer)`) at capture.
- After a sync, `set_opened_publication_version` stamps all layers of the publication
  and its root groups with the posted version. Group stamps are kept in sync but are
  not read for the base.
- `Loader.build_publication_style_task` takes the base/target version from the first
  item's version. Known gap: if dirty layers of one publication carry different
  versions, the first one is used and there is no warning yet; a future ticket on
  refreshing opened publications will handle it. Out of scope here.

### Dirty tracking and badge (`20261214-1020`)

- Opened publication vector and raster layers get `attach_dirty_tracking` (style
  only), attached after the QML is applied.
- `has_unsynced_style` / `should_badge` accept `RanaPublicationLayerRef`; the existing
  `IndicatorManager` badges layer and ancestor groups.
- Scenario WMS layers: no tracking, not syncable.

### Capture, select, dispatch: same as files (`20261214-1010`)

Publication styles follow the file style flow step for step
(`capture_style_items` → `SyncDialog` → `select_items` → `dispatch_style_items`):

- **Capture** (`LayerTreeMenuProvider.capture_publication_style_items(layers,
  for_close)`): one `StyleUploadItem` per dirty publication layer, built with
  `make_publication_style_upload_item`; `LiveLayerSource([layer])`, or
  `capture_layer_styles([layer])` when `for_close`. The item carries a
  `PublicationStyleTarget` (publication id, opened version read from the layer stamp
  at capture, node path) so it needs no live layer or group afterwards.
- **Select**: `select_items` keys style items through one helper: file items by
  `file_key(...)` as now, publication items by
  `SyncFileKey(project_id, "<publication_id>:<node_path>")`. Unselected snapshots are
  discarded as now.
- **Dispatch**: `dispatch_style_items` sends file items to `Loader.upload_styles` (as
  now) and publication items to `Loader.sync_publication_styles(items)`. It returns
  the file style task only (publication keys never overlap file data keys).
- **Removal prompt**: like file groups, publication items are captured in
  `queue_prompt_for_layer_ids` while the layers are alive and dispatched after the
  deferred dialog. **Close prompt**: captured in `prompt_to_sync_groups`, as files.

### Sync flow per publication (`20261214-0940`, `20261214-1020`)

1. `Loader.sync_publication_styles(items)` groups the items by publication.
2. Mark the publication as syncing (in-memory `LayerLockRegistry` key
   `sync_key(project_id, publication_id)`, same key function as files; ids never
   collide); if it already is: "A sync is already in progress.", its snapshots are
   discarded. No edit lock on the layers.
3. Main thread, synchronous, under `busy_cursor()` (restored while a prompt shows):
   - `GET versions/latest`; if `latest > opened`: conflict prompt (below).
   - `GET versions/{opened}`: base content.
   - `prepare_style_items` (as `upload_styles` does).
4. `StyleUploadTask` uploads one QML per layer via `api.upload_publication_style`
   (`POST /publications/{pid}/version/{opened}/styles`) and records the returned
   style ids. One task per publication.
5. On completion (main thread, `busy_cursor()` around the network calls, restored
   while a prompt shows), if every style of the publication uploaded:
   - build the payload as legacy does: a deep copy of the base content (legacy's
     shallow copy also edits the cached original), with `properties.style_id` set on
     the nodes matched by node path keys (a variant of
     `find_publication_map_layer_from_tree` matching index keys instead of names); a
     node not found raises (the base is the opened version, so this only happens on
     a bug or corrupt reference): nothing is posted and the layers stay dirty. The read
     shape is posted, with the deprecated top-level `style_id`/`min_max` dropped from
     layers (`copy_publication_version_with_style_ids`); a conversion to `Layer-Input`
     is only added if the server rejects it;
   - `api.upload_publication_version` (`POST /publications/{pid}/versions`) with
     `opened + 1` (or `latest + 1` after Overwrite);
   - on 409: same conflict prompt with the 409 details; Overwrite re-fetches latest
     and re-posts `latest + 1`; never the same number twice.
   - If any style failed: no version for this publication, all its layers stay dirty.
6. Post-state (below), clear the syncing mark, message bar summary.

Several publications in one sync are handled independently: one version each, a
cancel or failure of one does not stop the others.

### Conflict prompt (`20261214-0940`)

Per conflicting publication, **Overwrite / Cancel**:

> Publication "<name>" has a newer version (by <creator>, <relative time>) than the
> one you opened. Do you want to overwrite that version or cancel?

Cancel skips this publication: layers stay dirty, stamp unchanged.

### Post-state (`20261214-0955`)

- `rana/publication_version` := posted version on every layer of the publication and
  on its root groups (`set_opened_publication_version`). The layer stamp is the source;
  group stamps are not read for the base.
- `rana/style_dirty` cleared only for layers included in the posted version, matched by
  `(publication_id, node_path)`. Everything else stays dirty.
- The Browser is not re-fetched from the network (structure is assumed unchanged), but
  `Loader.publication_version_synced` (publication_id, opened_version, version,
  style_ids_by_node_path) lets a live `RanaPublicationDataItem` patch its own
  already-built leaves' cached `properties.style_id` and its `built_version` in place,
  so a layer re-opened right after a sync gets the new style without a stale-item
  round-trip. The item only patches itself when it is Populated and its
  `built_version` equals `opened_version`; otherwise it is left alone and rebuilt on the
  next refresh.

### Dialog and automatic prompts (`20261214-1010`)

- Publication layers appear in a separate **Publication styles** section of the
  same `SyncDialog`; file styles stay in **Style changes**. Both remain `SyncKind.STYLE`
  entries, so selection and dispatch behavior are unchanged. Each publication layer is
  one entry keyed by
  `SyncFileKey(project_id, "<publication_id>:<node_path>")`, path
  `publications/<publication>/<map>/<folder…>/<layer>`. The existing tree (tri-state
  folders, checkable leaves) gives per-layer selection.
- The dialog shows a file as a checkable row with its layers as plain rows beneath
  it. For a publication the layer *is* the checkable row, so its `ChangedFile` has no
  layers (`layers=()`); otherwise the layer name would appear again below itself.
  `group_files` always adds the layers, so these entries are built directly.
- The layer row uses the layer's own icon (`layer_icon_type`), not a file icon.
- The project row shows the project name: `RanaPublicationLayerRef` gets an optional
  `project_name` (`rana/project_name`, as files), written on open; older layers show
  the id, as files do.
- Removal and close prompts (`LayerRemovalSyncPrompt`, `ProjectCloseSyncPrompt`)
  find dirty publication layers among the removed layers (all for close) next to
  dirty file groups, capture them as above, and show one dialog.
- Close: pre-check and conflict prompt run inside the prompt; stamp/dirty updates
  after the post are no-ops once the layers are gone.

### Keys

Two keys, as for files; no new key definitions:

| Key | Purpose | File | Publication |
|---|---|---|---|
| `sync_key(...)` | sync-in-progress guard (`LayerLockRegistry`) | `(project_id, file_id)` | `(project_id, publication_id)` |
| `SyncFileKey(...)` | dialog selection | `(project_id, descriptor_id)` | `(project_id, "<publication_id>:<node_path>")` |

The guard is per publication (versions are per publication); selection is per layer.
`sync_key`'s second parameter is renamed to `resource_id`. `SyncFileKey` keeps its name.

## Data Model

Layer custom properties (existing, from feat_565): `rana/ref_kind = publication`,
`rana/project_id`, `rana/publication_id`, `rana/publication_node_path`,
`rana/file_id`, `rana/descriptor_id`, `rana/layer_in_file`, plus `rana/style_dirty`
(existing key, now also on publication layers) and `rana/project_name` (new on
publication layers, optional).

Publication layers: `rana/publication_version` (opened version, the source for the base;
updated after a successful sync). Publication group and root groups: `rana/publication_id`
and `rana/publication_version` mirror it.

New in-memory types (names indicative):

- `PublicationStyleTarget` (frozen): publication id, opened version, node path; new
  optional field `publication` on `StyleUploadItem` (`None` for file items).
- Per-publication sync state on the task/handler: base content, uploaded style ids per
  node path, chosen target version (`opened + 1` / `latest + 1`).

## API/Interface (indicative)

- `LayerTreeMenuProvider.capture_publication_style_items(layers, for_close=False)
  -> list[StyleUploadItem]`.
- `Loader.sync_publication_styles(items: list[StyleUploadItem]) -> None`: groups by
  publication, runs the flow above.
- `api.upload_publication_style` returns the style id (`str`, the 201 body); raises
  on a non-string body.
- `api.upload_publication_version` (existing): reuse; read 409 detail from
  `PublicationVersionConflict`.
- `api.get_publication_version_details(publication_id, latest=True)`: pre-check;
  `(publication_id, version, latest=False)`: base content.
- `layer_tree_menu`: publication branch for "Sync style(s) to Rana";
  `dispatch_style_items` routes publication items to the loader.
- `sync_changes`: publication layers as style entries; `sync_prompt_dialog`:
  `select_items` keys publication items; `close_sync_prompt`: find and capture dirty
  publication layers.

## Implementation slices (one PR)

- **S1 – Dirty tracking and badge**: tracking on opened publication layers;
  `has_unsynced_style`/`should_badge` for publication refs.
- **S2 – Manual sync**: context menu, dialog section (per layer), loader flow,
  conflicts and 409, post-state, sync-in-progress guard; opening reads
  `properties.style_id` instead of the deprecated top-level `style_id`
  (`publication_items.py:205`).
- **S3 – Automatic prompts**: removal and close prompts include publication layers.

## Manual test paths

- Open publication layers; change a style → layer and ancestor groups badged; opening
  itself does not badge; WMS scenario layers never badge.
- Context menu Sync on layer, folder, map, publication, `publications` root and a
  multi-selection over two publications → dialog lists per publication / per layer;
  deselect a layer → it stays dirty after sync; new version visible on Rana with the
  new style; layer and group version stamps updated.
- Sync foo but not bar of the same publication → bar stays badged; sync bar next →
  version + 1 again, no conflict prompt.
- Someone publishes a newer version in between → prompt names creator/time;
  Cancel → still dirty, no version; Overwrite → new version `latest + 1` with the
  opened content.
- Two publications, one conflicting → Cancel on one, the other still syncs.
- Simulated failed style upload → no version for that publication, layers dirty.
- Remove a dirty publication layer / group → prompt (also with no dirty file layers);
  sync from it → new version with the removed layer's style; close the project with
  dirty publication and file layers → one dialog with both.
- Pre-check and version post show a busy cursor; the cursor is normal while the
  Overwrite/Cancel prompt is open.
- Regression: file style and data sync, removal and close prompts for files.

## Out of Scope

- Open-time rule for opening a layer from a different version than the opened one
  (UX/PO).
- Browser action "Sync styles" on publication items (designed to be addable).
- Handling style edits made while a sync runs (separate fix, files and publications).
- Merging divergent versions.
- Removal/rename/move restrictions (feat_567).

## Known Gaps

- A style edit made while the sync runs is marked clean.
- Styles uploaded for a publication whose version is not posted stay unreferenced on
  the server.

## Open Questions

None.
