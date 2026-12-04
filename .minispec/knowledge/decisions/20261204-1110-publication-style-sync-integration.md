---
type: decision
id: 20261204-1110-publication-style-sync-integration
date: 2026-12-04
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/layer_management/layer_manager.py
  - rana_qgis_plugin/layer_management/layer_tree_menu.py
  - rana_qgis_plugin/layer_management/close_sync_prompt.py
  - rana_qgis_plugin/layer_management/sync_prompt_dialog.py
  - rana_qgis_plugin/layer_management/indicator_manager.py
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/workers/styling.py
tags: [publications, styling, sync, ui]
participants: [engineer, implementation-agent]
---

# Publication style sync: shared UI and tracking, separate upload transaction

## Context

File style sync uploads a descriptor `qml.zip` per file. Publication style sync
(legacy `legacy/loader.py:1420-1486`) uploads one publication style per layer
(`upload_publication_style(pub_id, opened_version, file_path, qml.zip)` → `style_id`)
and then creates **one** new publication version: copy of the opened version with the
`style_id`s patched (legacy locates nodes by name path), `version = latest+1`, POST;
409 → ask retry/overwrite. Legacy uploaded all vector/raster styles below the chosen
item (no dirty tracking).

The engineer wants integration where possible and a UI very similar to file sync
(selecting the styles to sync), while acknowledging the upload is fundamentally
different.

## Options Considered

### Option A: Shared UI/tracking, separate upload (chosen)
### Option B: Fully parallel machinery
- ❌ Two badges / two close prompts, duplicated logic
### Variant: all-or-nothing on failed style uploads
- ❌ One failing layer blocks syncing the others

## Decision

**Shared:**
- `rana/style_dirty` tracking (`attach_style_tracking`, no data tracking) and badge
  (`has_unsynced_style` also accepts publication refs via a separate
  `is_publication_linked`; `is_rana_linked` stays file-only because its other
  callers are file-data-sync paths: raster watching, fingerprints, data-sync state).
- `SyncDialog` for selection, with a separate "Publications" section; rows are layer
  nodes labelled `map / folder / layer`, grouped per publication.
- Close/removal prompt: one dialog covering file and publication changes.
- Layer-tree menu: "Sync style(s) to Rana" on publication layers and all publication
  groups; enabled when anything below is style-dirty and the publication is not locked.

**Publication-specific:**
- `PublicationLayerRef` custom properties: project id, publication id,
  node name path (map/folder/layer names, as legacy; robust across versions — see
  `20261204-1100`),
  file id, descriptor id, `layer_in_file`.
- `loader.upload_publication_styles(publication_id, items)` → `QgsTask`: build each
  `qml.zip` with existing `workers/styling.py` builders, upload → `style_id`.
- Then one version transaction on the main thread: fetch the publication group's
  version (`latest=False`), patch by name path, latest+1, POST. 409 → ask whether to
  save on top of the newer version; on yes re-fetch latest and POST again (legacy
  reused the stale number, so its retry could never succeed).
- Style tracking only: `attach_style_tracking` (split out of `attach_dirty_tracking`)
  connects `styleChanged`; no `afterCommitChanges`, no data-sync state.
- Partial success: the version includes successful uploads; failures are reported and
  remain dirty.
- On success: clear `style_dirty` for synced layers; bump the publication group's
  version.
- Lock per publication (`sync_key(project_id, "publication:<id>")`).

## Consequences

- Branch points in shared code: ref detection, grouping/sections in the prompt and
  dialog, and dispatch to the right upload.
- Close-time sync is fire-and-forget (as for files); a 409 question may appear after
  the project has been cleared.
