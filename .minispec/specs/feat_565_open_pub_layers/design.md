---
feature: feat_565_open_pub_layers
status: planned
created: 2026-12-04
decisions:
  - 20261204-1020-publication-local-storage-layout
  - 20261204-1030-publication-always-redownload
  - 20261204-1050-publication-open-eligibility
  - 20261204-1100-publication-layer-tree-placement
---

# Open Publication Layers Design

## Overview

Wire the placeholder "Open" actions of the publication Browser items
(`feat_4834_publication_items`) so that publication layers are added to the layer
panel in a hierarchy mirroring the Browser. Opened publication layers are read-only
for data. Style sync, removal/rename/move restrictions and the metadata model are
out of scope here (see "Out of Scope").

Delivered in one PR, built in separate steps (see `tasks.md`).

## User Stories

- As a Rana user, I want to open a publication layer (double-click or "Open") so that
  I can view it in QGIS.
- As a Rana user, I want to open a whole publication, map or folder at once, so that
  the layer panel shows the same structure as the publication.
- As a Rana user, I want opened publication data to be read-only, so that I do not
  edit data that cannot be pushed back to Rana.

## Investigation: caching

Data is **always re-downloaded** (legacy and native file flow):
`BaseDownloader.download_file` (`workers/download.py:244`) always calls
`download_url`, which overwrites the target; no ETag/`last_modified`/descriptor
check. Only scenario results prompt "Download again / Continue / Cancel". Kept as is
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

- Groups found/created by tag + path segment (as `find_or_create_rana_file_group`).
- Re-opening an open node replaces the layer (same node name path, same index).
- Publication group version stamp: on each open, `rana/publication_version` on the
  publication group is set to the version shown in the Browser. No version check
  (legacy behaviour). The stamp is written only; what it is used for later is decided
  in feat_566.

## Read-only data

- Vector layers: `setReadOnly(True)`, applied by the plugin on open.
- Re-applying read-only on project read is deferred until saving/reopening projects is
  supported.

## Open metadata (minimum)

The open pipeline writes the minimum needed to re-identify the opened layer, as layer
custom properties:

| Field | Provisional property | Source |
|---|---|---|
| publication_id | `rana/publication_id` | publication |
| node_path | `rana/publication_node_path` | map/folder/layer names |
| file_id | `rana/file_id` | version file |
| descriptor_id | `rana/descriptor_id` | version file |
| layer_in_file | `rana/layer_in_file` | layer node |

The final metadata model (reference class, property names, `project_id`, any further
fields) is to be finalised in feat_566 Task 1. Until then, the names above are
provisional and no class is named as final here.

Group stamps: the publication group carries `rana/publication_id` and
`rana/publication_version`; all groups carry `rana/path_segment`.

## Local storage

Legacy layout `get_local_publication_file_path(slug, file_id, publication_tree)` →
`<cache>/<slug>/publications/<*tree>/<stem>/<name>`
(`../../knowledge/decisions/20261204-1020-publication-local-storage-layout.md`).

## Open from one downloaded file

Several layers of one geopackage can sit in one publication folder. Opening each
through its own download fails: every download takes the file's lock
(`sync_key(project_id, file_id)`), so the second layer is refused with a misleading
"is being uploaded" message, and two downloads would write the same cache path.

- **Group by download target.** `open_publication_items` groups openable layers by
  `(project_id, file_id, folder path keys)`, the same inputs that determine the cache
  path. Layers of one file in different folders download separately. The confirmation
  threshold keeps counting distinct files.
- **One download per group.** `Loader.open_publication_layers(project, publication,
  version, [file_data, ...])` downloads the file once, then opens every layer in one
  callback. A single layer (double-click) is a group of one, so there is one path.
  Scenario WMS layers do not download and stay one by one.
- **Styles per layer.** The context holds all layers of the group. A new
  `get_style_zips()` (default: `[get_style_zip()]`) returns one zip per distinct
  `style_id`; `RanaFileDownloader.postprocess` extracts each into the same directory.
  Vector sidecars are named after the layer in the file, so styles of different layers
  do not collide. Rasters are one layer per file and keep a single style.
- **Lock.** Taken once per download group; "is being uploaded" remains only for real
  conflicts.
- **Failures.** Each layer that cannot be opened reports through the communication
  bar; one failed layer does not stop the others.
- **Cache path.** The publication becomes the first item of the publication tree:
  `<cache>/<project_slug>/publications/<publication name>_<publication id>/<*keys>/<stem>/<name>`,
  so identical map ids in different publications no longer share a directory and the
  folder stays readable. A renamed publication starts a new folder. Earlier cached
  files are downloaded again.

## Implementation steps (one PR)

See `tasks.md`. Order: eligibility → group/placement → open pipeline (vector, raster,
scenario WMS) → re-open → bulk open.

## Manual test paths

- Browser: double-click leaf; Open on leaf, folder, map, publication; disabled Open
  tooltip on schematisation / vector without `layer_in_file`.
- Bulk open: 10 files (no prompt), 11 files (prompt; cancel opens nothing).
- Layer panel: hierarchy mirrors the Browser; edit toggle disabled on opened vector
  layers; re-open same node (replaced, same group/index); re-open after the publication
  version changed (no prompt; added to the same group, version stamp updated).

## Out of Scope

- Style sync to Rana and style-related prompts (separate feature).
- Removal, rename and move restrictions (feat_567).
- Metadata model finalisation (feat_566 Task 1).
- Schematisations from publications (extension point only).
- Reusing cached downloads.

## Open Questions

None for this slice. Metadata property names are provisional until feat_566 Task 1.
