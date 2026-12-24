# Layer management

This document describes the module-level layer-opening functions used by the
Rana Browser. Download and styling mechanics are documented separately in
[`download_workers.md`](download_workers.md) and
[`styling_workers.md`](styling_workers.md). Unsynced-change tracking is
documented in [`dirty_tracking.md`](dirty_tracking.md).

## Layer-opening flow

After a `DownloadTask` completes, the Browser calls the appropriate opening
function for the downloaded resource:

- `open_rana_vector_layers()` opens all layers in a vector file;
- `open_rana_file_vector_layer()` opens one named vector layer; and
- `open_rana_file_raster()` opens a raster file;
- `open_rana_file_wms()` adds the WMS layers of a descriptor (its `wms` link) to the Rana layer tree, skipping layers that are invalid or lack code, name or label; and
- `open_rana_publication_vector_layer()`, `open_rana_publication_raster()` and `open_rana_publication_wms()` open one publication layer, read-only for data, into its publication group (see [Publication layers](#publication-layers)); and
- `open_rana_schematisation()` loads a downloaded schematisation revision (or the WIP revision) into the schematisation editor and tags its group (see below).
- `open_scenario_results_in_results_analysis()` opens a scenario using the Results Analysis plugin. See [`scenario_results.md`](scenario_results.md) for all details.

WMS opening is module-level, see
[`20260921-1800-wms-module-level-layer-opening.md`](../.minispec/knowledge/decisions/20260921-1800-wms-module-level-layer-opening.md).

The functions receive the local file path, Rana reference, and display-path
segments. They create QGIS layers, add them to the current project, and attach
dirty-state tracking to each linked file layer.

When a file is opened at the version its layers already have, the file openers
return the already-open layer instead of creating a new one
(`find_open_same_version_layer()`). A match needs the same project, file, layer
name, type and a non-empty `file_ref`; the layer id is not compared, so a
single-layer open and a whole-file open find each other. Nothing is removed, so
no removal sync prompt appears. `collect_open_file_layers()` lists the open
layers of a file for this and for the re-open check. See
[re-opening files with open layers](download_workers.md#re-opening-files-with-open-layers).

## Publication layers

Publication layers are opened through `Loader.open_publication_layers()`, which
receives all layers to open at once, downloads each file only once and then
calls the `open_rana_publication_*` functions for every layer of it (see
[`download_workers.md`](download_workers.md#opening-publication-layers)).
Vector layers are made read-only with `setReadOnly(True)`. The layer's style is
read from the explicit style path the loader passes in (the QML the download wrote
under `styling/`, see [`download_workers.md`](download_workers.md#opening-publication-layers));
a layer without a style file opens unstyled. The style is applied before the Rana
reference is written, so the style cannot overwrite it. Scenario layers stream from WMS and are not downloaded.
Publication layers are not linked to a Rana file for syncing: they carry a
publication reference instead (see [Rana references](#rana-references)).
`publication_layer_path_and_ref()` builds the group path and the reference for
a publication layer. Their style, not their data, can be synced back as a new
publication version (see [Publication
styles](styling_workers.md#publication-styles)).

## Schematisation opening and saving

Schematisations are opened from the Browser through double-click, context-menu,
multi-select, and folder-selection flows. The loader resolves the local working
directory before starting a `DownloadTask`. If a local WIP conflicts with the
requested revision, the user can replace it, store the download as a separate
revision, or cancel.

After loading, the top-level group is tagged with:

- `rana/schematisation_id`;
- `rana/revision_number`;
- `rana/schematisation_db_filepath`; and
- `rana/order_key`, which places the group among its sibling files (see
  [Layer order](#layer-order)).

That group receives a **Save revision** action in the layer panel. The action
handles unsaved edits in the open schematisation layers and uploads the local
working-in-progress (WIP) revision through the local WIP upload flow, using
`SchematisationUploadTask`. The action is disabled while an upload is active.
After a successful upload, the layer-group revision metadata
(`rana/revision_number` and related group tags) is not rewritten; the group
keeps the metadata it was loaded with.

A schematisation's local revision can also be uploaded from the Browser without
opening it as a WIP layer group. The file-browser **Save local revision** action
is that non-open-WIP entry point.

Both revision-upload entry points use the same message-bar lifecycle. A busy
bar shows while layer changes and revision metadata are prepared, and is
removed before the upload wizard opens. After the wizard is accepted, one
progress item is updated in place for the upload; progress ticks do not create
additional message-bar items. The item is removed on success, cancellation,
or failure, followed by a single final message. A model-checker failure makes
clear that the revision was uploaded but no model was created. When model
creation starts, the user can follow the job in the Processes panel.


## Layer-tree groups

The group builder performs a find-or-create walk for the supplied path:

```text
Project
└── files
    └── folder
        └── file.gpkg
            └── layer name
```

Group identity uses Rana reference metadata (`project_id` and path segment),
not display names alone. Reopening a file therefore reuses matching groups
without creating duplicate hierarchies, while same-named paths from different
projects remain distinct.

Each step of a path is a `PathSegment(key, name)`: the key is stored as the
group's `rana/path_segment` and identifies the group among its siblings, the
name is what the layer panel shows. File paths are unique within a folder, so
file groups use the name as key. A group without a path segment but with the
same name, for example one the schematisation editor created by name, is
adopted and tagged instead of duplicated, unless it already belongs to another
owner.

### Publication groups

Publication layers use the tree `<project>/publications/<publication>/<map>/<folder…>`,
mirroring the Browser. The project and `publications` groups are shared by all
publications of a project; the groups below carry `rana/project_id` and
`rana/publication_id`. Maps and folders use the key
`<index>:<name>`, the same segments as the Browser items, so same-named
sibling maps or folders stay separate groups. Publication layers carry their
opened version individually in `rana/publication_version`; this per-layer
stamp is the source of truth when detecting which publication versions are
open. Group version properties are not used for that lookup. Layers are
matched by their publication reference, so a layer remains associated with
its publication even if it is moved out of the publication group.

When a publication with opened layers has a newer server version, focus regain
keeps the existing Browser item and layer panel unchanged and marks the item
with an update badge. A publication counts as open when it has layers with a
version stamp; unstamped layers are ignored. Refresh is always available and
classifies the current state when triggered. Refreshing an outdated
publication with unsynced layer changes is blocked with a warning; otherwise an
outdated refresh asks for confirmation
before removing the publication's layers and groups, and any Rana groups left
empty above them. Batch refresh supports skip, close, close-for-all,
skip-for-all, and cancel choices; cancel closes nothing but the rest of the
refresh still runs. Refreshing the Rana root or a "Publications" item asks
these questions first and then refreshes the item itself, rebuilding only
unopened publications that are out of date. The badge is re-evaluated on
these refreshes, on focus regain and after a sync, not when layers are added
or removed by hand.

After a confirmed refresh, layers are not reopened automatically; the user can
open the desired version again from the Browser. Publication layers are placed
by their order key (see [Layer order](#layer-order)).

Vector files use the OGR provider and a `path|layername=...` data-source URI,
where the layer name is always the Rana layer name (the file descriptor's
`meta.layers[].name`). For a publication layer that is resolved from
`layer_in_file`, which is an id and can differ from the name (see
[`download_workers.md`](download_workers.md)). Style uploads read the name back
from the URI, so renaming the layer in the panel does not affect them.
Raster files create one `QgsRasterLayer`. If downloaded QML styling is
available, it is applied while the layer is created: files opened from the Files
tree use the sidecar next to the file, publication layers an explicit `qml_path`.

### Layer order

Each file is downloaded by its own `DownloadTask`, and its layers are added to
the layer panel when that task completes. Downloads run in parallel, so they
finish in any order, and appending would show the files in completion order
rather than the order of the Browser. Every Rana-created group and layer
therefore carries a **sibling order key**, and is inserted before the first
sibling with a greater key instead of at the end.


Every key is an `(int, str)` tuple, so two keys can always be compared. It is
stored as JSON in the `rana/order_key` property and is derived from the data
the Browser sorts by:

| Node | Key |
|---|---|
| project group, publication group | `(0, name.lower())` |
| `files`, `publications` group | `(0, "files")`, `(1, "publications")` |
| folder group | `(0, name.lower())` |
| file group, schematisation group | `(1, name.lower())` |
| layer or table in a file | `(0, name.lower())` |
| publication map, folder or layer | `(index, name.lower())`, from the segment key `<index>:<name>` |

The keys are built such that sorting follows that in the Rana datasource:
* files: alphabetically, with folders first
* publications: order as returned by the BE


## Rana references

Each opened layer stores its Rana reference as QGIS custom properties under the
`rana/` namespace. The reference kind (`rana/ref_kind`) is `file` for layers
opened from Files and `publication` for publication layers. A file reference
holds:

- project ID;
- project name (`rana/project_name`, optional: absent on layers linked
  before it was stored);
- Rana file path;
- file descriptor ID;
- vector layer ID, where applicable; and
- opened version (`rana/file_ref`, optional). It is set when the layer is
  opened and updated after a successful data upload of the file. Layers opened
  before it was stored have none, so their file counts as changed once on the
  next re-open.

A publication reference (`RanaPublicationLayerRef`) holds the project ID,
publication ID, Rana file path, a node path (the keys of the map, folders
and layer, for example `0:Map/0:foo/0:Layer`), the descriptor ID and
the layer name in the file. The metadata model for publication layers is not
final.

The reference helpers provide set, get, clear, and linked-state operations.
Custom properties persist with the QGIS project, so no separate reference
registry is required.

## Dirty-state tracking

Each linked layer tracks whether its data and style have unsynced local
changes, using different detection strategies for vector edits, raster file
changes, and style changes. This state gates the layer-tree save actions,
drives a layer-tree warning badge, and backs a prompt that offers to sync
before a project or layer is closed. See
[`dirty_tracking.md`](dirty_tracking.md) for the full state model and flow.

## Layer-tree synchronization menu

The layer-tree menu provider adds actions for Rana-linked groups:

- **Sync style to Rana** uploads style files for the linked layer or file; a
  file's style always covers all its layers in the project, also those outside
  the file's group;
- **Sync styles to Rana** is used when a group contains multiple files; and
- **Sync data to Rana** is available at file level only.

For publication layers and groups the menu offers **Sync style to Rana
Publication**, a separate action that syncs the style of the selected
publication layers as a new publication version. It works on the whole
selection (layer, folder, map, publication, the `publications` group, or
several of them). The file actions are unchanged and a mixed selection shows
both, each for its own kind.

Choosing a sync action opens a confirmation dialog listing the affected
files and layers, including a file's layers outside its group for a style
sync; publication layers are listed in a separate **Publication
styles** section. The user can deselect individual files or layers, and only
the checked ones are synchronized. See [`dirty_tracking.md`](dirty_tracking.md).

Data upload replaces the complete Rana file, so it is not offered for an
individual layer inside a multi-layer vector file. A central lock registry
prevents concurrent uploads and downloads of the same Rana file: opening a
file that is being uploaded is refused, and batch opens skip it. While a file
uploads, its vector layers are read-only, and a file with unsaved edits is not
uploaded. See [Sync locking](sync_locking.md). The loader also
checks that the remote target still exists immediately before saving, and
refuses a style sync when the same file layer is in the project twice (see
[Dirty state and failures](styling_workers.md#dirty-state-and-failures)).

## Local reference updates

The loader emits rename and delete signals after successful Browser actions.
The local-linking listener handles them as follows:

- renaming a file or folder updates the stored path prefix on affected layers;
- deleting a file or folder clears the affected Rana references; and
- the QGIS layers and their display names remain unchanged.

Remote changes cannot be observed proactively. A definitive not-found result
from the pre-save check clears the link and disables synchronization. A
transient verification error preserves the link and allows a later retry.
