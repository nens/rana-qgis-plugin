---
type: decision
id: 20261208-1010-publication-open-one-download-per-file
date: 2026-12-08
status: accepted
supersedes: 20261204-1020-publication-local-storage-layout
superseded_by: null
impacts:
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/data_items/publication_items.py
  - rana_qgis_plugin/workers/download.py
  - rana_qgis_plugin/utils/data_models.py
tags: [publications, download, cache, open]
participants: [engineer, implementation-agent]
---

# Publication layers open through one loader call; each file downloads once

## Context

Several layers of one geopackage can sit in one publication folder. Opening each layer
through its own download failed: every download took the file's lock
(`sync_key(project_id, file_id)`), so all but the first layer were refused with a
misleading "is being uploaded" message, and two downloads would write the same path.

Files solve this in `Loader.open_items`, which receives the whole selection and merges
requests per `(project, file)` before downloading. The publication path called the
loader once per layer, so the loader never saw the selection.

Styles belong to the publication **layer node** (`style_id`), not to the file: layers
of one file may have different styles, or share one. A publication style zip holds the
QML of exactly one layer, named after it (as written by the style builders); a file's
own style zip holds one QML per layer in the file.

## Options Considered

### Option A: Keep per-layer downloads, skip the lock
- ❌ Races on the same path, repeated downloads

### Option B: Group in the loader (mirrors `open_items`)
- ✅ One entry point for double-click, Open and multi-select; one download per file
- ❌ Download context must fetch several styles

### Option C: Group in the Browser items
- ❌ Every caller must group; the loader still cannot confirm or lock per download

## Decision

**Option B.**

- Browser items build `OpenPublicationLayerRequest`s and call
  `Loader.open_publication_layers(requests)` once; `open_publication_layer` is gone.
- The loader groups requests by `(project, publication, file, folder segment keys)`,
  the inputs of the cache path, downloads each group once and opens all its layers in
  one callback. Scenario layers stream from WMS and are not downloaded. Open kinds the
  loader cannot handle, including `None`, are reported as not supported.
- The confirmation (above 10) counts downloads, not files.
- The download lock is keyed by the local cache path (`lock_key` of `download_and_open`),
  so a publication download does not conflict with an upload of the same file.
- `PublicationFileDownloadContext` takes all layers of the group and fetches one style
  zip per distinct `style_id`, once. Layers without a `style_id` use the file's own
  style, which is extracted **first** so that publication styles overwrite the QMLs of
  their own layers in it.
- Cache path (replaces the layout of `20261204-1020`):
  `<cache>/<project slug>/publications/<publication name>_<publication id>/<segment keys>/<stem>/<name>`.

## Consequences

- A renamed publication gets a new cache folder; the old one stays on disk. Files cached
  under the old layout download again.
- Same layer twice in one folder with different `style_id`s still share a sidecar; last
  download wins (accepted in `20261204-1020`).
- Layer order in the layer panel is not guaranteed to match the Browser: layers of
  different files in one folder open per download, scenario layers first, and downloads
  finish in any order. Deferred.

## Updates

- 2026-12-09: the cache path, the grouping key and the style-zip ordering are replaced
  by `20261209-1349-publication-files-and-styling-storage` (one download per file per
  publication, one QML per layer in `styling/`).
