## Browser model

All model classes are `QgsDataItem` subclasses. Collection items are fertile and
load children lazily through `createChildren()`, which QGIS may invoke in a
background thread. Leaf items are marked populated and do not issue requests.

```mermaid
classDiagram
    QgsDataItem <|-- RanaRootDataItem
    QgsDataItem <|-- RanaProjectDataItem
    QgsDataItem <|-- RanaFileFolderDataItem
    RanaFileFolderDataItem <|-- RanaFilesDataItem
    QgsDataItem <|-- RanaFileDataItem
    QgsDataItem <|-- RanaFileLayerDataItem
    RanaDataItemProvider ..> RanaRootDataItem : creates
    RanaRootDataItem --> RanaProjectDataItem : creates projects
    RanaProjectDataItem --> RanaFilesDataItem : creates Files container
    RanaFilesDataItem --> RanaFileFolderDataItem : recursively creates folders
    RanaFileFolderDataItem --> RanaFileDataItem : creates files
    RanaFileDataItem --> RanaFileLayerDataItem : creates vector layers
    RanaProjectDataItem --> RanaPublicationsDataItem : creates Publications container
    RanaPublicationsDataItem --> RanaPublicationDataItem : creates publications
    RanaPublicationDataItem --> RanaPublicationFolderDataItem : builds maps and folders
    RanaPublicationFolderDataItem --> RanaPublicationLayerDataItem : builds layers
    QgsDataItem <|-- RanaPublicationsDataItem
    QgsDataItem <|-- RanaPublicationDataItem
    QgsDataItem <|-- RanaPublicationFolderDataItem
    QgsDataItem <|-- RanaPublicationLayerDataItem
```

### Root: `RanaRootDataItem`

The root is always visible at `/Rana`. On construction it only updates its display
name (`Rana` or `Rana [tenant]`). An existing session is restored lazily: the
first `createChildren()` call on an authenticated root calls `restore_session()`
to load the tenant list, so no request is made while QGIS starts. Authentication
details are documented in [the authentication flow](auth_flow.md).
Its context menu changes with authentication state:

- unauthenticated: Login and Settings;
- authenticated: Refresh, Logout, optional Switch tenant, Select projects, and
  Settings.

Double-clicking the root while unauthenticated runs the login flow; once login
succeeds, the default expand shows the projects. While authenticated, double-click
expands or collapses the root as usual.

Expanding an authenticated root calls `get_tenant_projects()`. Hidden project
IDs are filtered using the tenant-specific settings before
`RanaProjectDataItem` instances are returned.

The root item orchestrates login, logout, and tenant switching while the auth
module provides credential and OAuth helpers. It updates its display and refreshes
the tree when those operations complete. Successful Rana login also creates or
reuses the user's 3Di QGIS authentication configuration.

### Project: `RanaProjectDataItem`

A project is a fertile collection at `/Rana/projects/{project_id}`. Expanding
it creates `RanaFilesDataItem` and `RanaPublicationsDataItem` containers. Its
actions open the project in the web application or hide it in tenant settings;
hiding refreshes the parent.

### Folders: `RanaFileFolderDataItem` and `RanaFilesDataItem`

`RanaFilesDataItem` is the root-folder specialization with an empty folder path
and display name `Files`. A folder expansion calls
`get_tenant_project_files(project_id, params={"path": folder_path})` (omitting
the parameter for the root). Directory records recursively produce folders;
other records produce files. Folder actions are currently created as
unconnected `QAction` objects and vary for the root folder (root folders cannot
be deleted).

### Files: `RanaFileDataItem`

Files are custom items. Their icon and actions depend on `data_type`. Vector
files with a descriptor ID are fertile; raster and other file types are marked
populated. Expanding a vector file fetches its descriptor and creates one
`RanaFileLayerDataItem` per descriptor layer.

### Layers: `RanaFileLayerDataItem`

A layer is a populated custom leaf. It stores descriptor/layer identifiers,
uses the geometry type for its icon, and exposes an `Open in QGIS` action.

Opening files and layers is documented in
[`layer_management.md`](layer_management.md). The action downloads the Rana
resource and adds linked QGIS layers grouped according to the Browser path.
Linked layers can subsequently synchronize styles and file data from the
layer-panel context menu.

### Publications: `RanaPublicationsDataItem`

Each project also has a `Publications` container, a sibling of `Files` that sorts
after it. Its path is `<project path>/publications`. Expanding it calls
`get_project_publications(project_id)` and creates one `RanaPublicationDataItem`
per publication, sorted by name. Its context menu offers Create publication (opens
the web application) and Refresh.


### Publication: `RanaPublicationDataItem`

The publication information action opens `PublicationInfoDialog` with the
publication, project, error signals, and loader.

Expanding a publication makes two requests: `get_publication_version_details(id,
latest=True)` and `get_publication_version_files(id, version)`. The file response
is indexed by file ID so that each layer can be resolved to its file. The whole
subtree is then built eagerly: one `RanaPublicationFolderDataItem` per map, with
nested folders and layers in API order. Failures are reported as follows:

- no publication version (404 on the latest version): an info item, no signal;
- other fetch failures: a `QgsErrorItem` plus `fetch_error_occurred`;
- no connection: a `QgsErrorItem` plus `connection_lost`.

Refresh of a populated publication is handled by `equal()`. The publications root
fetches each publication's newest version number in the background (versions list,
`limit=1`), and `equal()` compares it with the version used for the current tree
without any network call. A changed
publication is replaced and collapses. A build that previously failed is always
replaced. A name-only change updates the displayed name in place. If the version
number could not be fetched, the existing item is kept. Unpopulated publications are always
kept. The Refresh action on a publication depopulates it and rebuilds it fully.

### Maps, folders and publication layers

`RanaPublicationFolderDataItem` is used for maps and folders. It is not fertile: its
children are created at construction and it is marked populated. Maps use the path
segment `map:<map_id>`. Folders and layers use `<index>:<name>`, where the name is
processed with `QgsDataItem.pathComponent()`. The index makes paths unique even
when sibling names are identical.

`RanaPublicationLayerDataItem` is a leaf. If the layer's `file_path` resolves to a
file, the item uses the file's icon and offers an Open action. If it does not
resolve, the item shows a warning icon with the tooltip "File not found" and has
no Open action.

`publication_open_kind()` decides what can be opened: a vector layer with a
`layer_in_file`, a raster, or a scenario layer with a `layer_in_file` (as WMS).
For other layers the Open action is disabled with a tooltip, and a double-click
shows the same message as a warning. Folders, maps and publications offer Open
when any layer below them can be opened. Double-click, Open and multi-select
build `OpenPublicationLayerRequest`s and call `Loader.open_publication_layers()`
once; bulk Open reports how many layers it skipped. See
[`download_workers.md`](download_workers.md#opening-publication-layers) and
[`layer_management.md`](layer_management.md#publication-layers).


## Signals and error handling

The shared signal hub (`ApiErrorSignals`) has three signals:

- `connection_lost`: emitted for `NetworkUnavailableError`;
- `request_timed_out`: emitted for `NetworkTimeoutError`, a subclass of
  `NetworkUnavailableError` that is caught first;
- `fetch_error_occurred(str, bool)`: emitted for `FetchError`, carrying the API
  error and whether to show it in an error dialog (`True`) or only log it
  (`False`).

The plugin connects these in `connect_signals()`: `connection_lost` shows a
"No connection to Rana" warning in the message bar, `request_timed_out` shows an
error bar ("A Rana request timed out. Check your network connection before
retrying."), and `fetch_error_occurred` shows an error dialog or writes to the
log depending on the flag. The root item's `createChildren()` catches all three
exception types, emits the appropriate signal, and returns a `QgsErrorItem` in
the browser tree. Folder and file items only distinguish `NetworkUnavailableError`
and `FetchError`, so a timeout there is reported as `connection_lost`. Thus the
user receives both immediate UI feedback and an item-level explanation:

```mermaid
sequenceDiagram
    participant QGIS
    participant Item as Root/Folder/File item
    participant API
    participant E as ApiErrorSignals
    participant UI as UICommunication

    QGIS->>Item: createChildren()
    Item->>API: fetch projects/files/descriptor
    alt success
        API-->>Item: data
        Item-->>QGIS: child data items
    else timeout (root item)
        API--xItem: NetworkTimeoutError
        Item->>E: request_timed_out.emit()
        E->>UI: bar_error("A Rana request timed out...")
        Item-->>QGIS: QgsErrorItem "Request timed out"
    else no network
        API--xItem: NetworkUnavailableError
        Item->>E: connection_lost.emit()
        E->>UI: bar_warn("No connection to Rana")
        Item-->>QGIS: QgsErrorItem
    else API fetch failure
        API--xItem: FetchError(message)
        Item->>E: fetch_error_occurred.emit(message, True)
        E->>UI: show_error(message)
        Item-->>QGIS: QgsErrorItem
    end
```

Authentication errors are handled at the root-item UI boundary using message-bar
notifications, error signals, and boolean results rather than `QgsErrorItem`s;
see [the authentication flow](auth_flow.md) for their handling. Logout clears both
Rana and 3Di credentials and refreshes the display.
