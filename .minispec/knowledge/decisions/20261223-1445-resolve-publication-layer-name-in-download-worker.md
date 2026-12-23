---
type: decision
id: 20261223-1445-resolve-publication-layer-name-in-download-worker
date: 2026-12-23
status: accepted
supersedes: 20261218-0813-layer-id-from-descriptor-at-open
superseded_by: null
impacts:
  - rana_qgis_plugin/workers/download.py
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/layer_management/layer_manager.py
tags: [styling, publications, descriptor]
participants: [margriet, agent]
---

# Resolve publication layer_in_file to the Rana layer name in the download worker

## Context

The Rana web client selects a layer's style from style.json by the file
descriptor's `meta.layers[].name`, which is also the layer name in the gpkg.
A publication layer only carries `layer_in_file`, which matches the descriptor's
`meta.layers[].id`, not its name. The native branch currently uses
`layer_in_file` directly as `|layername=` and to pick `{layer_in_file}.qml`,
and nothing resolves it to the descriptor name.

The legacy publication view matched `id == layer_in_file` against the
descriptor, but returned the `id` (an existence check only) and read top-level
`descriptor["layers"]` instead of `meta.layers`.

The name must be known before the layer is opened, because the QML lookup in
`PublicationFileDownloadContext.select_qml` needs it.

## Options Considered

### Option 1: Download worker

Fetch the descriptor once per file in `PublicationFileDownloadContext` (which
already fetches and caches style zips per file on the worker thread) and
resolve the name for each layer.

- ✅ Off the main thread, one fetch per file
- ✅ Name available for both QML selection and the opened layer's ref
- ❌ The open step depends on output from the download context

### Option 2: Publication item / open request

Resolve when building `OpenPublicationLayerRequest`, like legacy did.

- ✅ Simplest data flow
- ❌ Network on the main thread; one fetch per layer unless cached

### Option 3: Publication build

Resolve for all layers when the publication version is built.

- ✅ Unmatchable layers can be marked not openable
- ❌ Fetches descriptors for files that are never opened; slower expand

## Decision

We chose **Option 1 (download worker)** because the worker already does
per-file network work and the resolved name is needed there first (QML
selection). The resolved name then flows into opening (`|layername=`), from where style
uploads read it back via the source URI (see 20261223-1500).

## Consequences

### Positive

- ✅ Publication layers whose descriptor `id` differs from `name` open correctly
- ✅ QML selection and style.json use the same name as the web client

### Negative

- ⚠️ One extra descriptor request per opened publication file

## Code References

- QML selection: `rana_qgis_plugin/workers/download.py:PublicationFileDownloadContext.select_qml()`
- Open: `rana_qgis_plugin/layer_management/layer_manager.py:open_rana_publication_vector_layer()`
- Legacy reference: `rana_qgis_plugin/legacy/widgets/publication_view.py:166-197`
