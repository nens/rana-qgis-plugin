---
type: decision
id: 20261223-1540-fail-unresolvable-publication-layer
date: 2026-12-23
status: accepted
supersedes: 20261218-0830-missing-layer-id-no-fallback
superseded_by: null
impacts:
  - rana_qgis_plugin/workers/download.py
tags: [publications, descriptor, error-handling]
participants: [margriet, agent]
---

# Do not open a publication vector layer whose Rana layer name cannot be resolved

## Context

Per [20261223-1445](20261223-1445-resolve-publication-layer-name-in-download-worker.md)
the download worker resolves `layer_in_file` to `descriptor.meta.layers[id == layer_in_file].name`.
This fails when the descriptor cannot be fetched / has no `meta`, or when no
layer id matches (legacy treated the latter as a backend error).

## Options Considered

### A: Fail the layer with a warning (legacy behaviour)

- ✅ Never opens or styles the wrong table
- ❌ A failed descriptor fetch blocks opening

### B: Fall back to `layer_in_file` as the name

- ✅ Never worse than today for opening
- ❌ Silently uploads styles under the id when id != name, the exact bug being fixed

### C: Fetch error as download failure, missing id as layer failure

- ❌ More to design for little gain

## Decision

We chose **A**: the layer is not opened and the user gets a warning
(e.g. "Layer X not found in file Y"). Uploading styles under the wrong name
silently is worse than not opening. The descriptor fetch runs in the same
worker as the style zip fetch, so network failures typically fail the download
anyway.

## Consequences

- ✅ Single code path; the resolved name is always the descriptor name
- ⚠️ Publications whose descriptor is not (yet) processed cannot be opened as vector layers

## Code References

- `rana_qgis_plugin/workers/download.py:PublicationFileDownloadContext`
- Legacy reference: `rana_qgis_plugin/legacy/widgets/publication_view.py:191-197`
