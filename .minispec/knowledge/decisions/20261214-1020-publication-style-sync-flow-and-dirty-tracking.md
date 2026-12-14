---
type: decision
id: 20261214-1020-publication-style-sync-flow-and-dirty-tracking
date: 2026-12-14
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/workers/styling.py
  - rana_qgis_plugin/utils/api.py
  - rana_qgis_plugin/layer_management/layer_dirty_flags.py
  - rana_qgis_plugin/layer_management/layer_sync_state.py
  - rana_qgis_plugin/layer_management/layer_manager.py
tags: [publications, styling, sync, threading, dirty-tracking]
participants: [engineer, implementation-agent]
---

# Publication style sync: flow, threading and dirty tracking

## Context

Remaining defaults after the entry-point, version, conflict, post-state and dialog
decisions (2026-12-14). Existing building blocks: `attach_dirty_tracking`,
`IndicatorManager`, `StyleUploadTask`, `make_publication_style_upload_item`,
`upload_publication_style`, `upload_publication_version`.

## Decision

**Dirty tracking and badge**
- Opened publication vector and raster layers get `attach_dirty_tracking` (style
  only; data is read-only), attached after the QML is applied so opening does not
  mark them dirty.
- `has_unsynced_style` / `should_badge` also accept `RanaPublicationLayerRef`, so the
  existing `IndicatorManager` badges the layer and its ancestor groups.
- Scenario WMS layers are excluded (server-side style, nothing to upload).

**Flow per publication**
1. Main thread, synchronous (fast calls, `20260817-1400-sync-context-menu-operations`):
   `GET versions/latest` (pre-check), `GET versions/{opened}` (base content), conflict
   prompt if needed.
   These calls, and the version post after the task, run under `busy_cursor()`
   (restored while a prompt is shown), so the user sees the UI is busy.
2. `StyleUploadTask` (`QgsTask`) generates and uploads the QMLs via
   `make_publication_style_upload_item`, against the opened version number.
   `upload_publication_style` returns the style id (the 201 body is a plain string);
   the task keeps it per item.
3. On completion (main thread): deep-copy the base content and set
   `properties.style_id` on its nodes matched by node path keys (the top-level
   `style_id` is deprecated and not in the input schema); post the read shape as is,
   like legacy; `POST versions`;
   on 409 prompt again and re-post with a fresh latest number; stamp the group; clear
   dirty for the included layers.
- **All or nothing per publication**: if any style of a publication fails to upload,
  its version is not posted and all its layers stay dirty. Other publications in the
  same sync continue.

## Consequences

- No new threading pattern; the version post is a short synchronous call after the
  task, which also allows the 409 prompt on the main thread.
- Uploaded styles of a publication that is not posted remain unreferenced on the
  server.
