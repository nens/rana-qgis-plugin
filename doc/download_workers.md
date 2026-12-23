# Downloads

## Overview

Downloads are split into three responsibilities:

- **Download contexts** determine where a file is stored and which style files
  are written where.
- **Downloaders** know how to fetch a particular resource from Rana and write
  what the context asks for.
- **`DownloadTask`** runs one or more downloaders sequentially in the QGIS
  task manager, keeping the UI responsive.

The current orchestration uses `DownloadTask` (`QgsTask`).

## Contexts and downloaders

### Download contexts

```mermaid
classDiagram
    class AbstractDownloadContext {
        <<abstract>>
        +local_dir: Path
        +local_file_path: Path
        +prepare()
        +get_style_files()
    }
    class FileDownloadContext
    class TempDownloadContext
    class PublicationFileDownloadContext
    class ResultsDownloadContext
    class SchematisationRevisionDownloadContext
    AbstractDownloadContext <|-- FileDownloadContext
    AbstractDownloadContext <|-- TempDownloadContext
    AbstractDownloadContext <|-- PublicationFileDownloadContext
    AbstractDownloadContext <|-- ResultsDownloadContext
    AbstractDownloadContext <|-- SchematisationRevisionDownloadContext
```

### Downloaders and task coordination

```mermaid
classDiagram
    class BaseDownloader {
        <<abstract>>
        +file_id: str
        +download_file(signals)
        +postprocess()
    }
    class RanaDownloader
    class RanaFileDownloader
    class RanaRawResultsDownloader
    class RanaResultDownloader
    class SchematisationGeopackageDownloader
    class SchematisationRevisionDownloader

    BaseDownloader <|-- RanaDownloader
    RanaDownloader <|-- RanaFileDownloader
    RanaDownloader <|-- RanaRawResultsDownloader
    BaseDownloader <|-- RanaResultDownloader
    BaseDownloader <|-- SchematisationGeopackageDownloader
    BaseDownloader <|-- SchematisationRevisionDownloader
    BaseDownloader --> AbstractDownloadContext : uses
```

`AbstractDownloadContext` exposes `local_dir` and `local_file_path`. The
current tenant-file flow uses `FileDownloadContext`, which derives paths from
the Rana project/file information and can retrieve the file's QML styling.

Contexts implement the destination and the style files to write
(`get_style_files()`, which returns `StyleFile`s: target path, content and
whether to rescale; none by default). `prepare()` fetches what the context
needs once the file is downloaded; it runs on the worker thread before
`get_style_files()` and does nothing by default:

- `TempDownloadContext` manages transient files in a temporary directory.
- `FileDownloadContext` stores tenant files using the Rana cache and returns the
  entries of the file's descriptor style zip as style files next to the file. A
  raster's `physical_quantity.qml` is returned under the sidecar name and marked
  for rescaling.
- `PublicationFileDownloadContext` describes one file of a publication and all
  publication layers read from it. It resolves the local path and the QML of
  each layer (see [Opening publication layers](#opening-publication-layers)).
- `ResultsDownloadContext` resolves paths for scenario results.
- `SchematisationRevisionDownloadContext` manages a complete revision's
  destination and result metadata. Its directory is resolved through the
  schematisation WIP Replace/Store/Cancel flow.

Downloaders implement resource-specific download and post-processing:

- `RanaDownloader` provides common tenant-file URL and identity behavior.
- `RanaFileDownloader` downloads vector/raster files and processes QML styles.
- `RanaRawResultsDownloader` downloads and extracts raw result archives.
- `RanaResultDownloader` downloads an existing result attachment.
- `SchematisationGeopackageDownloader` downloads, extracts, and upgrades a
  schematisation geopackage.
- `SchematisationRevisionDownloader` downloads a complete revision, including
  its geopackage, rasters, and available model files, through
  `download_required_files()`.

`RanaFileDownloader` downloads a Rana tenant file and performs the applicable
post-processing, including QML extraction for supported vector and raster
files. It calls the context's `prepare()`, then writes the style files returned
by its `get_style_files()` (none by default), strips Rana properties from QMLs and
rescales the files the context marks for it. The downloader does not know where a
style goes or where it comes from: the context decides. Other downloader
implementations support scenario and schematisation flows.

Files opened in QGIS use the Rana root directory, set by the user setting
`Rana/root_dir` (default `~/Rana`). The projects cache is `<root>/Projects`
(`rana_cache_dir()` in `utils/settings.py`; `RANA_PROJECTS_DIR_NAME` in
`constant.py`). Schematisations are stored under `<root>/Models and Simulations`
(`RANA_MODELS_DIR_NAME`).

Scenario-result downloads have an additional orchestration layer around this same task model. The loader creates one `DownloadTask` per scenario, and a task can contain the raw `results.zip` downloader plus selected or default result downloaders. After a successful 3Di scenario download, the loader hands the local directory to a FIFO queue before opening it in Rana Results Analysis. The hand-offs are serialized even when multiple scenario download tasks are active. See [`scenario_results.md`](scenario_results.md) for more details.

## `DownloadTask`

`DownloadTask` accepts a list of downloaders and processes them in order. It:

1. checks for cancellation before each file;
2. emits `file_started`;
3. runs the downloader and its post-processing;
4. emits `file_failed` for failures or `file_downloaded` on success; and
5. updates task progress.

The loader uses these signals to display progress and to open the downloaded
file in the QGIS layer panel after completion.

```mermaid
sequenceDiagram
    participant Browser
    participant Loader
    participant Task as DownloadTask
    participant Downloader as RanaFileDownloader
    participant Context as Download context
    participant API
    participant QGIS as Layer panel

    Browser->>Loader: Open in QGIS
    Loader->>Task: addTask(download jobs)
    Task->>Downloader: download_file()
    Downloader->>API: fetch file
    API-->>Downloader: file data
    Downloader->>Context: prepare()
    Downloader->>Context: get_style_files()
    Context->>API: fetch style zip(s)
    API-->>Context: style data
    Context-->>Downloader: style files to write
    Downloader-->>Task: success or failure
    Task-->>Loader: progress/signals
    Loader->>QGIS: create linked layer(s)
```

## Opening one or more files

The Browser supports opening a vector file, raster file, or individual vector
layer by double-clicking it or choosing **Open in QGIS**. Files, folders, and
individual vector layers can also be selected together. Multiple layers
selected from the same file are merged into a single download; selecting the
whole file subsumes any individually selected layers from it. Folder
selections are traversed recursively, and overlapping selections are
de-duplicated before one batch task is created. Larger or nested selections
require confirmation.

The resulting layers are grouped according to their Rana path. See
[`layer_management.md`](layer_management.md) for the layer-tree side of this
flow.

### Re-opening files with open layers

Before a project file is downloaded, `Loader.open_items()` checks whether its
layers are already open (`Loader.confirm_changed_files()`):

- The latest version is looked up (`get_latest_file_ref()`, the newest history
  entry, plus the file details). If the lookup fails, the file opens as before.
  The ref found pins the request, so the download is of exactly that version.
- **Same version:** the file opens from the local copy, without a download.
  Already-open layers are kept (`find_open_same_version_layer()`), so the
  layer-removal sync prompt does not fire.
- **Changed version,** or open layers without a stored version
  (`Loader.classify_reopen_request()`):
  - if any open layer of the file has unsynced changes, the file is skipped
    with one message-bar warning;
  - otherwise one Yes/No question per request lists the files and their open
    layers. Yes reloads all open layers of the file at the new version. No
    aborts the whole request.
- **Same version, requested layer with unsynced changes:** the file is skipped
  with the same warning. For a vector request, only the requested layer names
  count, so a changed `foo` does not block `bar`. For a whole-file request, all
  open layers of the file count.


## Opening publication layers

Publication layers are opened with `Loader.open_publication_layers()`, for a
double-click as well as for **Open** on a layer, folder, map or publication and
for multi-select. The Browser items only build one
`OpenPublicationLayerRequest` per layer; the loader sees the whole selection,
as `open_items()` does for files:

1. Scenario layers are opened directly from WMS, without a download. Requests of
   a kind the loader cannot handle are reported as not supported.
2. The other requests are grouped by project, publication and file, the inputs
   of the local path. Layers of one file download once, wherever they sit in the
   publication's maps and folders.
3. Above 10 downloads the user is asked to confirm; cancelling opens nothing.
4. Each group is downloaded once. When the download finishes, one callback
   opens every layer of the group; a layer that cannot be opened is reported
   in the message bar and does not stop the others.

Each publication has a cache folder
`<root>/Projects/<project slug>/publications/<publication name>_<publication id>/`
(the id keeps publications apart; a renamed publication starts a new folder)
with two subfolders:

- `files/<rana file path>` holds the data, mirroring the file's path in the
  project, so different files with the same name never collide. It never holds
  a `.qml`, so QGIS cannot auto-apply a sidecar style.
- `styling/<node path keys>.qml` holds one QML per publication layer, named after
  the layer's node path (for example `styling/0_Map/1_Folder/0_Layer.qml`). The
  node path keys are `<index>:<name>`, so same-named siblings stay apart.

Styles belong to the publication layer (`style_id`), not to the file, so one
download can need several styles. `PublicationFileDownloadContext.get_style_files()`
returns one QML per layer that has a style: the layer's publication style, else
the file's own style (a raster as `physical_quantity.qml` or `<file stem>.qml`).
Each zip is fetched once. The open step passes the layer's style path explicitly
to the layer opener; a layer without a style file opens unstyled.

A vector layer's `layer_in_file` is the layer id in the file descriptor, not its
name. Before the style files are collected, `prepare()` fetches the descriptor
once per vector file (on the worker thread, through `fetch_rana_layer_names()`)
and stores each id's `meta.layers[].name`, the Rana layer name.
`get_style_files()` only reads those stored names, and `get_rana_layer_name()`
hands a layer's name to the open step. The QML is looked up under the escaped
Rana layer name, falling back to `<layer_in_file>.qml` for styles uploaded
before styles were named after the Rana layer name. A layer whose id is not in
the descriptor, or whose descriptor cannot be read, has no Rana layer name: it
is not opened and the message bar shows a warning. The download holds a lock on the local path, which is the shared
`files/` path (see [Sync locking](sync_locking.md#download)).

## Signals

| Signal | Meaning |
|---|---|
| `file_started(str)` | The next download has started. |
| `file_failed(str, str)` | A file failed, with its identifier and error. |
| `file_downloaded(str)` | A file completed; payload is its local path. |

Cancellation is checked between files. A failure is recorded and the task
continues with the remaining jobs; the task result is unsuccessful if any
file failed.

Schematisation revision downloads remove the target revision directory when a
download fails, preventing partial files from being treated as a complete
revision. Existing data may be replaced according to the earlier WIP decision;
atomic temporary-directory promotion is not currently used.
