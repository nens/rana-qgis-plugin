---
type: decision
id: 20261210-1000-download-context-style-files
date: 2026-12-10
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/workers/download.py
  - rana_qgis_plugin/utils/zip.py
  - rana_qgis_plugin/loader.py
tags: [download, styling, contexts, interface]
participants: [engineer, implementation-agent]
---

# Download contexts return the style files to write; the downloader only writes them

## Context

`20261209-1349` stores publication styles as one QML per layer under `styling/`,
not as zips extracted next to the data. `RanaFileDownloader.postprocess` could
only extract zips returned by `context.get_style_zips()` flat next to the downloaded
file, and then rename a raster's `physical_quantity.qml` to the sidecar name.
Publications need to write individual QMLs at other paths. Adding a second hook
(`get_style_files()`) next to `get_style_zips()` would make the downloader, and
every new context, depend on which hook a context implements.

## Options Considered

### Option A: A publication-specific downloader subclass
- ✅ Keeps `RanaFileDownloader` Files-only
- ❌ The subclass has to reach into the context for the layers and paths
- ❌ `Loader.download_and_open` needs a downloader-class parameter

### Option B: Two hooks on the context (`get_style_zips()` and `get_style_files()`)
- ✅ The Files flow stays untouched
- ❌ The downloader and every context must know which hook applies; the publication
  context needs a stub for the unused one

### Option C: One hook, `get_style_files()`, for every context
- ✅ A single interface: the downloader does not know what kind of context it has
- ✅ The context decides where each style goes, as it already decides where the file
  goes; the downloader only fetches from Rana and writes
- ❌ The Files flow changes: its extraction and the raster rename move into
  `FileDownloadContext`

## Decision

**Option C.** Downloaders know how to download from Rana; contexts know the purpose
of the download and where things are stored.

- `AbstractDownloadContext.get_style_files()` returns `list[StyleFile]`
  (`path`, `content`, `rescale`), none by default. `get_style_zip(s)` is no longer
  part of the interface.
- `RanaFileDownloader.postprocess` writes every `StyleFile`, strips Rana properties
  from `.qml` files and calls the existing rescale for files marked `rescale`.
- `FileDownloadContext` builds its files from the file's style zip, read in memory
  with `read_flat` (replaces `extract_flat`): entries land flat next to the file, and
  a raster's `physical_quantity.qml` is returned under the sidecar name with
  `rescale=True`, replacing any `<stem>.qml` in the zip, as before.
- `PublicationFileDownloadContext` returns one QML per layer at its `styling/` path:
  the layer's publication style, else the file's own style (`select_vector_qml`: by
  layer name; `select_raster_qml`: `physical_quantity.qml`, else `<file stem>.qml`).
  Each zip is fetched once. A layer without a style gets no file.
- Only a raster can be rescaled; a vector layer named `physical_quantity` is not.

## Consequences

- No publication downloader class and no `downloader_class` parameter in the loader.
- A new kind of context gets styling by implementing one method.
- The Files tests build a real `FileDownloadContext` and patch only the network fetch.
- Behaviour of the Files flow is unchanged in effect (same files, same rename and
  rescale); it should be checked manually when this area changes.
