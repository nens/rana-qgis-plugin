---
feature: feat_565_open_pub_layers
status: complete
created: 2026-12-04
decisions:
  - 20261204-1020-publication-local-storage-layout
  - 20261204-1030-publication-always-redownload
  - 20261204-1050-publication-open-eligibility
  - 20261204-1100-publication-layer-tree-placement
  - 20261208-1000-publication-path-segments
  - 20261208-1010-publication-open-one-download-per-file
---

# Open Publication Layers Design

## Overview

Wire the placeholder "Open" actions of the publication Browser items
(`feat_4834_publication_items`) so that publication layers are added to the layer
panel in a hierarchy mirroring the Browser. Opened publication layers are read-only
for data. Style sync, removal/rename/move restrictions and the metadata model are
out of scope here (see "Out of Scope").

Delivered in one PR, built in separate steps (see `tasks.md`). Several points deviate
from the first design after review; they are described below and in the two decisions
of 2026-12-08.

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
  publication is not supported" when `None`; double-click shows the same message as a
  warning and opens nothing (for a missing file: "Could not open <name>: file not
  found."). The click still counts as handled.
- Layer item without file: no "Open" (unchanged).
- Map/folder/publication: "Open" enabled when any descendant is openable; bulk open
  skips the rest and reports how many were skipped.
- Bulk open: confirmation above 10 downloads (see "Open from one downloaded file"),
  **no** hard limit.
- Future schematisations: new enum member + branch + handler delegating to the
  schematisation editor path; no item-class changes.

## Layer tree

(`../../knowledge/decisions/20261204-1100-publication-layer-tree-placement.md`,
`../../knowledge/decisions/20261208-1000-publication-path-segments.md`)

```
<project>
└─ publications
   └─ <publication>     rana/publication_id, rana/publication_version
      └─ <map>          path segment key "map:<map_id>"
         └─ <folder>    path segment key "<index>:<name>"
            └─ <layer>  vector sub-layer | raster | WMS layer
```

- Each group is identified by a `PathSegment(key, name)`: the key is stored as
  `rana/path_segment` and identifies the group among its siblings, the name is shown
  in the layer panel. Keys equal the Browser item path segments, so same-named
  sibling maps or folders get separate groups. File groups use `PathSegment.from_name`
  (key == name).
- Groups are found or created by `find_or_create_groups` (tag + key + identity
  metadata). An untagged group with the same name, for example one made by name by the
  schematisation editor, is adopted and tagged, unless it carries a different owner.
- Re-opening an open node replaces the layer (same name and source, same index).
- Version stamp: on each open, `rana/publication_version` on the **publication group
  only** is set to the version shown in the Browser; the map and folder groups below
  carry none. No version check (legacy behaviour). The stamp is written only; what it
  is used for later is decided in feat_566.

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
| project_id | `rana/project_id` | project |
| node_path | `rana/publication_node_path` | segment keys of map/folders + layer name, e.g. `map:12/0:foo/Layer` |
| file_id | `rana/file_id` | version file |
| descriptor_id | `rana/descriptor_id` | version file |
| layer_in_file | `rana/layer_in_file` | layer node |

The layers carry a `RanaPublicationLayerRef` (kind `publication`) with these fields. The
final metadata model (any further fields, property names) is to be finalised in
feat_566 Task 1; until then the names above are provisional.

Group stamps: the publication group carries `rana/publication_id` and
`rana/publication_version`; all groups below the shared root carry `rana/project_id`,
`rana/publication_id` and `rana/path_segment`.

## Open from one downloaded file

(`../../knowledge/decisions/20261208-1010-publication-open-one-download-per-file.md`,
replaces the layout of `20261204-1020`)

Several layers of one geopackage can sit in one publication folder. Opening each
through its own download would fail on the file lock and write the same cache path
twice. The loader therefore receives all layers at once, as files do in `open_items`.

- **One entry point.** Browser items only build `OpenPublicationLayerRequest`s and call
  `Loader.open_publication_layers(requests)`: double-click sends one request, bulk and
  multi-select Open send all openable layers. `open_publication_layer` does not exist.
- **Group by download target.** The loader groups requests by `(project, publication,
  file, folder segment keys)`, the inputs of the cache path. Layers of one file in
  different folders download separately. Scenario WMS layers are not downloaded and open
  directly; request kinds the loader cannot handle (including `None`) are reported as
  not supported.
- **Confirmation.** Above 10 downloads (not files) the loader asks first; cancel opens
  nothing. Bulk open still reports how many layers it skipped.
- **One download, one callback.** `download_and_open_publication_layers` downloads the
  file once; the callback opens every layer of the group. A layer that cannot be opened
  reports `Could not open <name>.` through the communication bar and does not stop the
  others.
- **Lock.** Keyed by the local cache path (`lock_key` of `download_and_open`), so it
  does not conflict with an upload of the same file; a second open of the same group
  while it downloads says "<file> is already being opened".
- **Styles per layer.** `style_id` belongs to the layer node, not the file.
  `PublicationFileDownloadContext` holds all layers of the group; `get_style_zips()`
  (default `[get_style_zip()]`) returns one zip per distinct `style_id`, each fetched
  once. A publication style zip holds one QML, named after its layer; the file's own
  style (used for layers without `style_id`) holds one per layer in the file and is
  extracted **first**, so a layer's own style always overwrites it. Rasters keep a
  single style.
- **Cache path.** `<cache>/<project slug>/publications/<publication name>_<publication id>/<segment keys>/<stem>/<name>`:
  the publication is the first item of the tree, keys keep same-named siblings apart.
  A renamed publication starts a new folder; earlier cached files download again.

## Implementation steps (one PR)

See `tasks.md`. Order: eligibility → group/placement → open pipeline (vector, raster,
scenario WMS) → re-open → bulk open → one download per file → review fixes (path
segments, group adoption, version stamp, removal of the old layer managers, double-click
feedback).

## Manual test paths

- Browser: double-click leaf; Open on leaf, folder, map, publication; disabled Open
  tooltip on schematisation / vector without `layer_in_file`; double-click on those and
  on a layer without file shows a warning.
- Bulk open: 10 files (no prompt), 11 files (prompt; cancel opens nothing); a map with
  several layers from one geopackage opens all of them after one download; the same
  file in two folders downloads twice.
- Same-named sibling folders (and maps): one layer from each opens in two separate
  groups with that name; cache folders differ (`map_<id>`, `<index>_<name>`).
- Layer panel: hierarchy mirrors the Browser; edit toggle disabled on opened vector
  layers; re-open same node (replaced, same group/index); re-open after the publication
  version changed (no prompt; added to the same group); `rana/publication_version` only
  on the publication group, updated.
- Regression for files: open vector, raster, scenario WMS and a schematisation from
  Files (no duplicate empty group next to the schematisation group); data sync, style
  sync, rename, delete.

## Out of Scope

- Style sync to Rana and style-related prompts (separate feature).
- Removal, rename and move restrictions (feat_567).
- Metadata model finalisation (feat_566 Task 1).
- Schematisations from publications (extension point only).
- Reusing cached downloads.

## Open Questions

- **Layer order in the layer panel.** The panel should mirror the Browser, but layers
  are added in download-completion order, scenario layers first, and layers of
  different files in one folder can be interleaved. A fix was prototyped (each map,
  folder and layer carries its position among its siblings, stored on the node, and is
  inserted before the first sibling with a higher position) and reverted pending a
  decision on the name of that position (`index` vs `publication_index`, not `order`).
  Publications under `publications` are not ordered either (the Browser sorts them by
  name).
- **Style API.** The plugin reads the top-level `style_id` of a layer node, which the
  API spec marks deprecated and read-only (`properties.style_id` is the writable
  field), and fetches styles through `GET .../publications/{id}/styles/{style_id}/...`,
  also marked deprecated in favour of `GET /tenants/{t}/styles/{style_id}/...`. The
  style ID comes from the layer in the specific publication version being opened.
- **Wording** for a vector layer without `layer_in_file`: it gets "Opening vector from
  a publication is not supported", which reads oddly.
