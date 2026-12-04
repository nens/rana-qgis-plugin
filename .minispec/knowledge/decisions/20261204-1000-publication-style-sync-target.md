---
type: decision
id: 20261204-1000-publication-style-sync-target
date: 2026-12-04
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/layer_management/layer_tree_menu.py
  - rana_qgis_plugin/workers/styling.py
tags: [publications, styling, sync]
participants: [engineer, implementation-agent]
---

# Publication layer style sync writes a publication style

## Context

Layers opened from a publication get a "sync style" action (and sync-on-close).
The style can be stored either on the publication (`style_id` on the layer node of
a publication version) or on the underlying file's descriptor (`qml.zip`).

Legacy (`legacy/loader.py:1448-1486`) uploads a publication style, writes the new
`style_id` into a copy of the version's map tree and POSTs a new publication version.

## Options Considered

### Option A: Publication style (legacy behaviour)
- ✅ Only affects what the publication shows; the file's default style is untouched
- ✅ Matches legacy
- ❌ Each sync creates a new publication version; conflict handling needed
- ❌ Layer refs must identify publication, version and node position

### Option B: File descriptor style
- ✅ Reuses existing file style sync almost unchanged
- ❌ Changes the file's style for every consumer, including other publications

## Decision

**Option A.** A publication is a curated view; its styling belongs to it.

## Consequences

- Opened publication layers carry publication refs (not file refs) so that style
  sync targets the publication.
- Style sync results in a new publication version; versioning/conflict behaviour is
  a separate decision.
- The open path loads the publication style (`style_id`) and falls back to the file
  descriptor style when the layer has no `style_id`.
