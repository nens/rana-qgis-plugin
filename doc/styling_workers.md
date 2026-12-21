# Styling uploads

## Overview

Styling uploads convert QGIS layer styles into the files expected by Rana and
upload them in a background QGIS task. The implementation uses
`StyleUploadTask` (`QgsTask`).

The process is separated into:

- **style builders**, which discover layers and generate QML and other style
  files; and
- **`StyleUploadTask`**, which selects a builder, validates it, uploads the
  generated files, and reports progress.

## Style builders

```mermaid
classDiagram
    class StyleBuilder {
        <<abstract>>
        +get_files()
        +validate_layers() bool
        +clean()
        +save_qml_style_to_file()
    }
    class RasterStyleBuilder
    class VectorStyleBuilder
    class VectorStyleBuilderAllLayers
    class VectorStyleBuilderSingleLayer

    StyleBuilder <|-- RasterStyleBuilder
    StyleBuilder <|-- VectorStyleBuilder
    VectorStyleBuilder <|-- VectorStyleBuilderAllLayers
    VectorStyleBuilder <|-- VectorStyleBuilderSingleLayer
```

The builder is selected from the file data type:

- `RasterStyleBuilder` handles one raster layer;
- `VectorStyleBuilderAllLayers` handles all layers in a vector file;
- `VectorStyleBuilderSingleLayer` handles one named layer in a vector file;

Builders generate and validate styles without owning API orchestration:

- `RasterStyleBuilder` validates one raster layer and generates QML and
  colormap data.
- `VectorStyleBuilderAllLayers` generates styles for all layers in a vector
  file.
- `VectorStyleBuilderSingleLayer` selects and styles one named vector layer.

The vector builders share layer discovery and QML generation behavior. Builders
use temporary directories and clean them after generation.

Builders use a temporary directory for generated files and clean it up after
each item. A builder must find the expected QGIS layer(s) before an upload can
start.

## `StyleUploadTask`

`StyleUploadTask` accepts one or more `StyleUploadItem` objects and processes
them sequentially in the QGIS task manager. For each item it:

1. checks cancellation;
2. creates and validates the appropriate builder;
3. generates the style files;
4. calls the item's upload function; and
5. emits completion or failure and cleans up temporary files.

```mermaid
sequenceDiagram
    participant User
    participant Menu as Layer-tree menu
    participant Dialog as SyncDialog
    participant Loader
    participant Task as StyleUploadTask
    participant Builder
    participant Rana as Rana API

    User->>Menu: Sync file style to Rana
    Menu->>Menu: capture style items, build SyncChanges
    Menu->>Dialog: show changed files
    Dialog-->>Menu: selected files (or cancel)
    Menu->>Loader: dispatch_style_items(checked items only)
    Loader->>Task: addTask(style items)
    Task->>Builder: validate and generate styles
    Builder-->>Task: QML/style files
    Task->>Rana: upload styling
    Rana-->>Task: success or failure
    Task-->>Loader: progress/completion
```

## Layer-panel actions

Before dispatching, the action shows a `SyncDialog` ("Continue sync" /
"Cancel sync") listing the changed files. Only checked files are passed to
`Loader` as `StyleUploadItem`s; cancelling dispatches nothing.

Rana-linked groups in the QGIS layer panel expose **Sync file style to Rana** (or
**Sync styles to Rana** for a folder containing multiple files). The action is
enabled only when a linked layer has a dirty style state. It is disabled while
the referenced Rana file is being synchronized.

Data synchronization is separate from styling and is file-level only. An
individual layer inside a multi-layer vector file cannot upload data by
itself, because Rana replaces the complete file. See
[`layer_management.md`](layer_management.md) for the complete user flow.

## Publication styles

Opened publication layers can be restyled in QGIS and the style synced back to
Rana. A publication is versioned, and a style lives in the version's tree, so
syncing a style creates a **new publication version** that points at the new
style instead of replacing a file's style.

**Items.** `capture_publication_style_items()` builds one `StyleUploadItem` per
dirty publication layer that has an opened version. Besides the usual fields,
the item carries a `PublicationStyleTarget` (`publication_id`, the opened
version and the node path of the layer), which is what separates it from a file
item. `style_item_key()` keys it by publication and node path, so the dialog
selection and `select_items()` work as for files. The layers' styles are read
live, or from a snapshot when the layer is about to be removed (see
[`dirty_tracking.md`](dirty_tracking.md)).

**Flow.** `Loader.sync_publication_styles()` groups the items per
`(project_id, publication_id)` and runs the following for each publication on
its own, so one publication failing or being cancelled does not stop the others:

1. Take the sync key of the publication (see [`sync_locking.md`](sync_locking.md)).
   If it is held, a "sync already in progress" warning is shown and nothing
   starts.
2. Under a busy cursor, read the latest version. If it is newer than the one the
   layers were opened from, someone else published in between and the user
   chooses **Overwrite** or **Cancel**; the prompt names the creator and time.
   Cancel stops with the layers still dirty. Overwrite targets `latest + 1`.
   Without a newer version the target is `opened + 1`.
3. Read the opened version as the base and prepare the styles (the same builders
   as for files).
4. `StyleUploadTask` uploads each style and collects the new style ids by item.
5. On completion, `post_publication_version()` copies the base version, replaces
   the style id of each synced node
   (`copy_publication_version_with_style_ids()`) and posts it with the target
   version number. If the server reports a conflict at this point the user is
   asked again, and a version number is never posted twice.
6. On success the opened version is stamped on the layers and publication-root
   groups, `rana/style_dirty` is cleared on the synced layers only (matched by
   `(publication_id, node_path)`), and an info message names the new version.
   `Loader.publication_version_synced` lets a live Browser item for this
   publication patch its cached style ids and `built_version` in place, without
   a network refresh, but only when it is populated and was built from the
   opened version; otherwise it is rebuilt on the next refresh (see [`RanaPublicationDataItem.on_version_synced`](../rana_qgis_plugin/data_items/publication_items.py)).

The sync key is released when the flow ends, whether it completed, was cancelled
or failed.

```mermaid
flowchart TD
    Menu([Sync style to Rana Publication\nor close or removal prompt]) --> Dialog[SyncDialog: checked layers]
    Dialog --> Group[sync_publication_styles:\ngroup items per publication]
    Group --> Key{Sync key\nof the publication free?}
    Key -- No --> Warn([Warn: sync in progress])
    Key -- Yes --> Latest[Read latest version]
    Latest --> Newer{Latest newer than\nopened version?}
    Newer -- Yes --> Ask{Overwrite or Cancel?}
    Ask -- Cancel --> Stop([Stop, layers stay dirty])
    Ask -- Overwrite --> Target1[target = latest + 1]
    Newer -- No --> Target2[target = opened + 1]
    Target1 --> Upload[StyleUploadTask:\nupload each style]
    Target2 --> Upload
    Upload --> Ok{All styles uploaded?}
    Ok -- No --> Fail([taskTerminated: no version,\nlayers stay dirty])
    Ok -- Yes --> Post[post_publication_version:\ncopy base, set style ids, post target]
    Post --> Conflict{Conflict?}
    Conflict -- Yes --> Ask
    Conflict -- No --> Done[Stamp version, clear style_dirty\non synced layers, info message]
    Done --> Patch[emit publication_version_synced:\nlive Browser item patches its\ncached style ids + built_version]
```

**Failures.** A style that fails to upload makes the task fail: no version is
posted and every layer stays dirty. A node path that can no longer be found in
the base version raises before anything is posted, which also leaves the
layers dirty and shows an error. Styles already uploaded for a version that is
not posted stay unreferenced on the server.

**Known gaps.** A style edit made while a sync runs is marked clean.

**Layer-panel action.** Publication layers and groups have **Sync style to Rana
Publication**, separate from the file action (see [Layer-panel
actions](#layer-panel-actions)).

## Dirty state and failures

`styleChanged` marks a linked layer with `rana/style_dirty`. The flag is
cleared only after a successful style upload; failures and cancellation leave
it set so the user can retry. Unsynced style also shows a warning badge in the
layer tree (`IndicatorManager`) and enables the context-menu action; see
[`dirty_tracking.md`](dirty_tracking.md).

Before a style upload, the loader verifies that the Rana file descriptor still
exists. An authoritative not-found response clears the link and disables
future Rana actions for that layer. Network and other transient errors abort
that attempt but preserve the link for a later retry.
