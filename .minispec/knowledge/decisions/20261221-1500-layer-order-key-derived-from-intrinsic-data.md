---
type: decision
id: 20261221-1500-layer-order-key-derived-from-intrinsic-data
date: 2026-12-21
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/layer_management/layer_manager.py
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/data_items/publication_items.py
  - rana_qgis_plugin/data_items/file_items.py
tags: [layer-ordering, data-items, publications]
participants: [engineer, build agent]
---

# Layer order key is derived from intrinsic per-item data, not a browser position snapshot

## Context

Layers opened from a Rana file or publication should land in the layer panel
in the same order the datasource browser shows them. Today,
`add_layer_to_group` (`layer_manager.py:469-492`) always appends, so the
actual order depends on which `DownloadTask` finishes first
(`loader.py:2625-2690`), not on the browser's order.

Fixing this requires attaching an "order key" to each opened layer that can
be compared against its siblings' keys regardless of completion order. The
open question was where that key comes from.

An initial idea was to capture each selected item's row position among its
siblings at the moment of opening (either by recomputing a sort client-side,
or by reading live `QModelIndex` rows from the browser widget). This was
rejected: the Rana browser is dynamic (new files can appear in a project
between sessions, or even while a dialog with cached state is open), and a
position is only valid for the sibling list that existed when it was
captured. A later-added file shifts the "true" position of everything after
it, so previously stored positions silently go stale and can collide with a
new item's freshly computed position.

Investigation showed the plugin already computes stable, intrinsic order
keys for its browser items, just not in a form that's propagated to opened
layers:

- `RanaFileFolderDataItem` / `RanaFileDataItem` already call
  `setSortKey(f"0:{name.lower()}")` / `f"1:{name.lower()}"`
  (`file_items.py:84,351`) — folders before files, case-insensitive name.
- `PublicationsDataItem` sorts publications by `name.lower()`
  (`publication_items.py:400`).
- Publication maps/folders/layers are tagged
  `f"{index}:{name.lower()}"` where `index` is the position in the
  publication's own server-returned manifest array
  (`publication_items.py:314,611`), and this exact `PathSegment.key` is
  already threaded end-to-end into `publication_layer_path_and_ref`
  (`layer_manager.py:339-367`) via `file_data.parent_segments` and
  `file_data.layer_segment` (`publication_items.py:233-248`).

None of these are snapshots of sibling position: a name is intrinsic to the
item, and a publication's manifest index is intrinsic to that publication
version, not to how many siblings currently exist. Adding a new file to a
folder, or a new publication to a project, never changes any other
sibling's key.

## Options Considered

### Option 1: Capture live sibling position at selection time

Read each selected item's row among its siblings from the browser's
`QModelIndex` (or recompute an equivalent sort) when the open request is
built.

- ✅ Guaranteed to match whatever the browser displays at that instant.
- ❌ Stored keys go stale as soon as the datasource gains or loses items,
  since a position's meaning depends on the full sibling list it was taken
  from.
- ❌ Requires either reimplementing the browser's sort order independently
  (duplicating logic we don't fully control) or threading live view state
  into the open flow, which doesn't exist today.

### Option 2: Derive the key from intrinsic, already-computed data

Reuse the same values the plugin already uses for its own `setSortKey()`
calls and for publication group identity (`PathSegment.key`), and store
them on the opened layer.

- ✅ No new sorting logic: the values already exist and are already
  threaded through the request objects for publications.
- ✅ Stable under datasource changes: a key never depends on how many
  siblings exist, so it never goes stale.
- ✅ Small diff: layers/tables inside one vector file need no new
  plumbing, since the browser already shows them by name (see Negative).
- ❌ For files/folders, the key isn't literally stored anywhere yet; it
  must be derived from the existing `parents: list[str]` path at request
  time, by classifying the last segment as "file" and the rest as
  "folder".

## Decision

We chose **Option 2: derive the key from intrinsic, already-computed
data**, because it eliminates the staleness problem entirely (no
snapshotting of sibling counts) and reuses infrastructure (`PathSegment`,
`setSortKey` conventions) that already exists for a different purpose
(group identity / browser display), rather than inventing a parallel
ordering mechanism.

## Consequences

### Positive

- ✅ Order keys remain correct even if the Rana project's files or
  publications change between opening and re-opening layers.
- ✅ Publication layer ordering needs almost no new code: the path is
  already built by `publication_layer_path_and_ref`.
- ✅ File/folder ordering reuses the exact convention QGIS's browser
  already uses (`0:`/`1:` + lowercased name), so the two can't disagree.
  Publication sort keys are zero-padded so the Browser follows the
  publication's order beyond nine items (see the companion insertion
  decision).

### Negative

- ⚠️ Layers/tables inside one vector file don't call `setSortKey()`, so
  `QgsDataItem::sortKey()` falls back to `name()` and
  `QgsBrowserProxyModel` shows them sorted by name, case-insensitively, not
  in descriptor order. Their key is therefore `(0, name.lower())`, and no
  descriptor index is threaded through.
- ⚠️ Each Rana file gets its own layer-tree group (the file name is part
  of `parents`), so file and folder ordering is applied when groups are
  created, not when layers are added. Group creation therefore needs a key
  per path segment.

### Key shape

Only the sibling-local key is stored (siblings share their parent path, so
a full-path tuple adds nothing), and every key is an `(int, str)` tuple:
folders `(0, name)`, files `(1, name)`, publication manifest items
`(index, name)`, other plain names `(0, name)`, and `files`/`publications`
as `(0, "files")`/`(1, "publications")`. A uniform shape means two keys can
always be compared without a `TypeError`, even after a user drags a node
into an unrelated group.

### Neutral

- Top-level Files-vs-Publications group ordering (`_CANONICAL_GROUP_ORDER`,
  `layer_manager.py:185`) is expressed as order keys too, so that separate
  mechanism goes away (see the companion insertion decision).
- The schematisation group sorts as a file `(1, group_name)`; its
  contents are out of scope.

## Code References

- Append-only placement to fix: `layer_manager.py:469-492`
  (`add_layer_to_group`)
- Existing sort conventions to reuse: `file_items.py:84,351`,
  `publication_items.py:314,400,611`
- Existing publication path plumbing to reuse:
  `layer_manager.py:339-367` (`publication_layer_path_and_ref`),
  `publication_items.py:233-248` (`RanaPublicationFileData`)
- File/folder path to derive keys from: `loader.py:3406,3447,3474,3494`
  (`parents` construction)

## Related Decisions

- 20261221-1510-insert-layers-and-groups-by-order-key

## Notes

`add_layer_to_qgs_project` (`layer_manager.py:495-500`) is a separate,
root-level path used only by the simulation wizard
(`simulation_wizard.py:5105,5116`) for potential-breaches/flowlines layers.
It is not part of the Rana file/publication open flow and is out of scope.
