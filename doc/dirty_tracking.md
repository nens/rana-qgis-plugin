# Dirty-state tracking

This document describes how the plugin tracks unsynced local changes on
Rana-linked layers, and how that state is surfaced and acted on. Layer
opening and Rana-reference metadata are documented in
[`layer_management.md`](layer_management.md).

## Why

A Rana-linked layer's local file or style can diverge from what is stored in
Rana (edits committed in QGIS, a style change, or a raster file replaced on
disk). The plugin needs to know when that happens so it can enable the right
"Save ... to Rana" actions, show a warning badge, and prompt before changes
are lost when a layer, group, or project is closed.

## State model

State is stored as QGIS custom properties on the layer, under the `rana/`
namespace, so it persists with the project without a separate registry:

| Property                   | Meaning                                              |
| --------------------------- | ----------------------------------------------------- |
| `rana/data_sync_state`     | One of `clean`, `dirty`, `unknown` ([`LayerSyncState`](../rana_qgis_plugin/layer_management/layer_sync_state.py)) |
| `rana/style_dirty`         | Boolean: style changed locally since the last sync    |
| `rana/data_fingerprint`    | Raster only: baseline fingerprint of the uploaded file |

`LayerSyncState` is a tri-state, not a boolean:

- **`clean`** — matches the last synced/uploaded state.
- **`dirty`** — known local changes exist.
- **`unknown`** — dirtiness can't currently be determined (e.g. a raster
  whose baseline fingerprint is missing or unreadable).

Consumers do **not** all treat `unknown` the same as `dirty` — see
[Consequences of each state](#consequences-of-each-state) below for exactly
which ones do. `layer_sync_state()` (`layer_sync_state.py`) is the single read
path; it lazily computes and caches the state via `rana/data_sync_state` if
it hasn't been set yet.

Style dirtiness (`has_unsynced_style()`) and data dirtiness are tracked and
cleared independently, since a user can change one without the other.

## How state becomes dirty

Vector and raster data use different detection strategies, because a vector
layer has an in-QGIS edit/commit lifecycle to hook into, while a raster is
just a file on disk that can change outside QGIS entirely.

**Vector data** — `attach_dirty_tracking()` (`layer_dirty_flags.py`) connects
`QgsVectorLayer.afterCommitChanges` to set `rana/data_sync_state` to `dirty`.
This is event-driven: dirtiness is known immediately after a commit.

**Raster data** — there is no commit signal, so dirtiness is inferred by
comparing the uploaded file against a stored baseline:

- `fingerprint_file()` (`file_fingerprint.py`) hashes the file's name, size,
  and nanosecond mtime (not its contents) into a short digest.
- `capture_raster_baseline()` (`raster_dirty_evaluator.py`) stores that
  digest as `rana/data_fingerprint` and marks the layer `clean`, right after
  a layer is opened or a data upload succeeds. It is skipped when a raster
  layer is kept on a same-version re-open (`Loader.open_file`), so its dirty
  state survives.
- `evaluate_raster_data_dirty()` recomputes the current fingerprint and
  compares it to the baseline, setting `clean`/`dirty`/`unknown` accordingly.

```mermaid
flowchart TD
    Start([evaluate_raster_data_dirty]) --> Eligible{Linked gdal raster\nwith a resolvable source path?}
    Eligible -- No --> Unknown1[UNKNOWN]
    Eligible -- Yes --> Baseline{rana/data_fingerprint\nstored?}
    Baseline -- No --> Unknown1
    Baseline -- Yes --> Readable{Current file stat\nreadable now?}
    Readable -- No, e.g. missing/locked --> Unknown2[UNKNOWN]
    Readable -- Yes --> Compare{fingerprint == baseline?}
    Compare -- Yes --> Clean[CLEAN]
    Compare -- No --> Dirty[DIRTY]
```

The fingerprint is a hash of the file name, size, and nanosecond mtime — not
file contents — so this is a cheap stat-based check, not a checksum of the
raster data itself. A restored or copied-back file with identical name, size,
and mtime would read as `clean`, even if the underlying bytes had briefly
differed; sub-mtime-resolution writes are not expected in practice for the
cache-directory files this is scoped to.

This comparison needs to be triggered from somewhere, which is
[`RasterWatch`](../rana_qgis_plugin/layer_management/raster_watch.py)'s job:
it registers a `QFileSystemWatcher` on each linked raster's source file,
debounces bursts of filesystem events (default 1.5 s), and then calls
`evaluate_raster_data_dirty()` for the affected layers. It also re-attaches
the watch when a file is atomically replaced (Qt drops the watch on the old
inode). Layers are tracked from `layersAdded` and untracked on
`layersWillBeRemoved`/`cleared`.

```mermaid
sequenceDiagram
    participant FS as Filesystem
    participant Watcher as QFileSystemWatcher
    participant RW as RasterWatch
    participant Timer as Debounce timer (1.5s, single-shot)
    participant Eval as evaluate_raster_data_dirty
    participant Prop as Layer custom properties

    FS-->>Watcher: fileChanged / directoryChanged
    Watcher-->>RW: on_path_changed(path)
    RW->>RW: refresh_layer_watches()\n(re-arm watch if atomically replaced)
    RW->>RW: queue affected layer_id(s)
    RW->>Timer: start() / restart()
    Note over Timer: further FS events before timeout\nonly add to the pending set
    Timer-->>RW: timeout -> evaluate_pending_layers()
    loop each pending layer
        RW->>Eval: evaluate_raster_data_dirty(layer)
        Eval->>Prop: read rana/data_fingerprint
        Eval->>Prop: write rana/data_sync_state
    end
```

Because filesystem events can be missed or delayed, dirtiness is also
re-evaluated on demand immediately before anything that needs an accurate
answer — the context menu and both `close_sync_prompt.py` classes call
`evaluate_raster_data_dirty()` for the relevant layers right before deciding
what to show.

**Style** — `styleChanged` (connected for both vector and raster layers in
`attach_dirty_tracking()`) sets `rana/style_dirty = True`. There is no
baseline/fingerprint model for style; any change marks it dirty.

**Publication layers** are read-only for data, so they only track style:
`rana/style_dirty` is set through `attach_style_dirty_tracking()` when a
publication vector or raster layer is opened. Opening itself does not mark the
layer dirty. Publication WMS layers (scenario results) never track style and
are never badged. `has_unsynced_style()` treats a layer with a publication
reference like a layer with a file reference, so the badge, the context menu
and the close/removal prompts all see publication style changes. Publication
layers have no data state.

## How state is cleared

Clearing only happens after the corresponding sync reports success, and
differs by kind:

- **Style sync** — `rana/style_dirty` is removed
  (`Loader.handle_sync_completed()` in `loader.py`) only on the watched layers
  that did not change while the style upload task ran. A style edit made during
  the task leaves that layer dirty, because the edited style was not uploaded.
- **Publication style sync** — `rana/style_dirty` is cleared only after the new
  publication version has been posted
  (`Loader.post_publication_version()`), and only on the layers that were part
  of it, matched by `(publication_id, node_path)`, and that did not change while
  the task ran. Layers the user deselected, layers in the same publication that
  were not synced, and layers edited during the task stay dirty. See
  [Publication styles](styling_workers.md#publication-styles).
- **Vector data sync** — `rana/data_sync_state` is set back to `clean`.
- **Raster data sync** — `finish_raster_upload()` compares the file's current
  fingerprint with the `start_fingerprint` taken just before the upload read
  the file. If they match, `capture_raster_baseline()` stores the new
  baseline (the file's mtime/size changed, but the content is now what's on
  the server). If the file changed during the upload, the layer stays `dirty`,
  because those edits were not uploaded. A missing start fingerprint counts as
  changed.

Data sync is cleared per file, from `Loader.handle_data_file_completed()`,
as soon as that file has uploaded, not when the whole task finishes.

A failed or canceled task leaves the dirty state untouched, including style
state for layers that were watched during a style sync.

## Consumers

Four things read `layer_sync_state()`/`has_unsynced_style()`, and they
deliberately don't all react the same way:

### Consequences of each state

| Data state | "Sync data to Rana" action | Layer-tree badge | Close/removal prompt | Re-open |
| ---------- | --------------------------- | ----------------- | ---------------------- | ------- |
| `clean`    | disabled                    | not shown          | not raised             | not blocked |
| `dirty`    | enabled                     | shown              | raised                 | blocked |
| `unknown`  | enabled                     | **not shown**      | **not raised**         | not blocked |

(Style dirtiness is a separate boolean and is always treated the same way
everywhere: dirty style enables "Sync style to Rana", shows the badge, and
raises the prompt.)

So an `unknown` raster — e.g. its cache file briefly becomes unreadable, or
its baseline fingerprint is missing — gets no passive warning at all: no
badge in the layer tree, and no prompt when the layer, its group, or the
project is closed. The only place it's visible is that "Sync data to Rana"
stays enabled in the context menu, so a user who checks can still sync it
manually; nothing surfaces it to a user who doesn't check. This is a
deliberate asymmetry: the badge and close-prompt are reserved for *confirmed*
local changes to avoid false positives, while the manual action stays
available whenever data isn't confirmed clean, as a fallback. If this
trade-off ever needs revisiting (e.g. because `unknown` turns out to be more
common than expected in practice), start from `should_badge()` and
`collect_dirty_file_groups()`, both of which currently check for `DIRTY`
only.

### Re-open check (`Loader.unsynced_layer_names`)

When a project file with open layers is opened again, `Loader.unsynced_layer_names()`
decides whether the file is blocked. A layer counts when its data state is
`dirty` or it has unsynced style; `clean` and `unknown` do not block. For a
changed version all open layers of the file are checked. At the same version
only the requested layers are checked, since those are the ones that would be
replaced. See [re-opening files with open layers](download_workers.md#re-opening-files-with-open-layers).

### `layer_tree_menu.py`

For a Rana-linked group, "Sync style to Rana" is enabled when any contained
*file* layer has `has_unsynced_style()` (publication layers nested under the
same group, e.g. below a project root, are excluded — their dirty style only
drives **Sync style to Rana Publication**); "Sync data to Rana" is enabled when any
contained layer's `layer_sync_state()` is not `clean` (so `dirty` or
`unknown`). Both are disabled while the file's sync key is locked (see
[Sync locking](sync_locking.md)), regardless of dirty state. Choosing either action opens `SyncDialog` to
confirm (see `LayerTreeMenuProvider.sync`); the on-demand route also lists
layers whose data state is `unknown` (`include_unknown_data`), matching the
enabled state of the action, whereas the close/removal prompt does not.

Publication layers have their own action, **Sync style to Rana Publication**,
separate from the file actions. It applies to the selected layers and to the
layers under selected groups (`view.selectedNodes()`), so a layer, folder, map,
publication, the `publications` group or a selection over several publications
all work. It is enabled when any of those layers has an unsynced style and none
of their publications is being synced (the sync key of the publication is not
held). The action captures the dirty layers, opens `SyncDialog` and
dispatches the checked ones. A selection that contains both file and
publication layers shows both actions, each syncing only its own kind. The menu
is built from one getter per group type (`get_schematisation_actions`,
`get_file_group_actions`, `get_publication_style_action`); `on_context_menu`
adds a single separator when any of them returns an action.

### [`IndicatorManager`](../rana_qgis_plugin/layer_management/indicator_manager.py)

Attaches a warning-icon `QgsLayerTreeViewIndicator` to a layer in the layer
tree view when `should_badge()` is true — unsynced style, **or** data state
exactly `dirty` (not `unknown`) — and recomputes the same badge on ancestor
groups so an unsynced change is visible without expanding the tree. It
tracks `customPropertyChanged` on each project layer to react to dirty-state
changes, and keeps indicators in sync as the tree is built or torn down
(`addedChildren`/`willRemoveChildren`/`removedChildren`).

### [`close_sync_prompt.py`](../rana_qgis_plugin/layer_management/close_sync_prompt.py)

Warns before unsynced changes would be lost, and offers to dispatch the
existing sync actions instead of just closing silently. A file group is
considered for the prompt when it has unsynced style, **or** when a
contained layer's data state is exactly `dirty` (`unknown` is excluded, same
as the badge). The prompt is a `SyncDialog` tree (project, folders, file,
layers) built from `SyncChanges`, which is read from the layers and uses the
Rana reference (path, project name), not the (possibly renamed) QGIS layer-tree
group label. The upload items (`UploadableLayerItem` / `StyleUploadItem`) are
used for dispatch only; they are matched to tree rows through `SyncFileKey`
(`file_key`), and only checked files are dispatched.

A file style covers every layer of the file, so for style the dialog and the
upload also include the file's layers outside the file group
(`file_style_changes()`); data stays limited to the dirty groups.

Publication layers with unsynced style are part of the same prompt
(`collect_dirty_publication_layers()`). Each dirty layer is one entry of
the dialog, in a separate **Publication styles** section, shown as
`publications/<publication>/<map>/<folder…>/<layer>`. The tree is built from
the publication and node-path keys, so publications, maps, folders and layers
with the same name stay separate branches. A layer without an opened publication
version is skipped, because there is no version to sync it to. Unlike a file,
whose layers are synced together, a publication layer is synced by itself:
removing one layer prompts only for that layer, not for its dirty siblings.
Everything selected for one publication ends in one new version.

Two classes handle two different triggers, built on a shared
`SyncPromptAction` (ask + dispatch-or-discard) so both produce the identical
dialog/outcome:

- **`ProjectCloseSyncPrompt`** — whole-project clear/switch/quit.
- **`LayerRemovalSyncPrompt`** — an individual dirty layer/group removed
  while the project stays open.

For the signals involved and the cascade-batching/dedup mechanics, see
[`signals.md`](signals.md#closeremoval-sync-prompt). Each class's decision
flow:

**`ProjectCloseSyncPrompt`** — triggered once, synchronously, when the whole
project is cleared (closing, switching projects, or quitting QGIS all clear
the project this way). The entire layer tree is still intact at this point,
so it scans everything in one pass and prompts immediately — no timer, no
accumulation:

```mermaid
flowchart LR
    aboutToBeCleared([aboutToBeCleared]) --> on_project_about_to_be_cleared
    on_project_about_to_be_cleared --> collect_dirty_file_groups
    on_project_about_to_be_cleared --> collect_dirty_publication_layers
    collect_dirty_file_groups --> dirty{Any dirty file groups\nor publication layers?}
    collect_dirty_publication_layers --> dirty
    dirty -- yes --> prompt_to_sync_groups
    prompt_to_sync_groups --> prompt_and_dispatch
    prompt_and_dispatch --> dialog[SyncDialog]
    dialog --> checked[dispatch checked items]
```


**`LayerRemovalSyncPrompt`** — triggered when a single layer or group is
removed while the project stays open (e.g. deleting it from the Layers
panel). It's constructed with a reference to a `ProjectCloseSyncPrompt`
instance and reads its `is_clearing` flag as a guard, so it stays out of the
way when a whole-project clear (above) is already handling the same removal.

Unlike the project-clear route, this one has two separate entry points that
can both fire for the *same* removal, and they're handled differently:

- `layersWillBeRemoved` (the project's layer registry reporting a layer is
  about to be deregistered) is handled immediately — the affected layers are
  already fully known from the signal's argument, so there's nothing to wait
  for:

```mermaid
flowchart LR
    layersWillBeRemoved([layersWillBeRemoved]) --> on_layers_will_be_removed
    on_layers_will_be_removed --> pending{"Layer IDs already in\n_prompted_layer_ids?"}
    pending -- Yes --> skip(["Skip, already queued"])
    pending -- No --> prompt_for_layer_ids
    prompt_for_layer_ids --> find_dirty_groups
    prompt_for_layer_ids --> find_dirty_publication_layers
    find_dirty_groups --> dirty{Any dirty file groups\nor publication layers?}
    find_dirty_publication_layers --> dirty
    dirty --> prompt_and_dispatch
    prompt_and_dispatch --> dialog[SyncDialog]
    dialog --> checked[dispatch checked items]
```

- `willRemoveChildren` (the layer *tree* reporting nodes about to be
  detached) is handled differently, because removing one group can fire this
  signal several times in a row — once per nested child group — as QGIS
  tears the tree down bottom-up. Each firing only captures its own dirty
  items and appends them to a pending list; nothing is prompted yet:

```mermaid
flowchart LR
    willRemoveChildren([willRemoveChildren]) --> on_will_remove_children
    on_will_remove_children --> pending{"Layer IDs already in\n_prompted_layer_ids?"}
    pending -- Yes --> skip(["Skip, already queued"])
    pending -- No --> queue_prompt_for_layer_ids
    queue_prompt_for_layer_ids --> find_dirty_groups
    queue_prompt_for_layer_ids --> find_dirty_publication_layers
    find_dirty_groups --> dirty{Any dirty file groups\nor publication layers?}
    find_dirty_publication_layers --> dirty
    dirty --> add[append to pending items and merge SyncChanges]
```

  A zero-delay, single-shot `QTimer` is (re)started every time this
  appending happens. Because the timer's interval is 0 ms, it never fires
  mid-cascade — Qt only runs queued zero-delay timeouts once the current
  batch of synchronous signal emissions has fully unwound, i.e. after QGIS
  has finished removing every sibling in this cascade. When it does fire, it
  calls `prompt_and_dispatch` exactly once with everything accumulated so
  far, so one group removal (which can span several `willRemoveChildren`
  calls) still produces a single prompt instead of one per child group. If
  another removal starts before the timer fires, it's restarted rather than
  duplicated, so it only ever fires once per settled batch.
