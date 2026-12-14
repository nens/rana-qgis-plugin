---
type: decision
id: 20261214-1010-publication-styles-in-sync-dialog
date: 2026-12-14
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/layer_management/sync_changes.py
  - rana_qgis_plugin/layer_management/sync_prompt_dialog.py
  - rana_qgis_plugin/layer_management/close_sync_prompt.py
  - rana_qgis_plugin/layer_management/sync_summary.py
  - rana_qgis_plugin/layer_management/layer_tree_menu.py
  - rana_qgis_plugin/utils/data_models.py
tags: [publications, styling, sync, dialog, prompts]
participants: [engineer, implementation-agent]
---

# Publication styles are a section of the shared SyncDialog, selectable per layer

## Context

Manual sync, layer removal and project close all use `SyncDialog`
(`20260818-1041-close-project-sync-prompt`), which lists dirty *files* per kind
(Data, Style), selectable per file. Publication layers must join manual sync and both
automatic prompts.

## Options Considered

### Option A: Extend `SyncDialog` with a publication-styles section
- ✅ One prompt on close/removal when files and publications are both dirty
- ✅ Manual sync dialog for free
- ❌ `SyncChanges`/`SyncFileKey` are file-centric and need a publication variant

### Option B: Separate publication prompt
- ❌ Two prompts in a row; duplicated dispatch

Selection unit: per publication (like files) or per layer.

## Decision

**Option A, selectable per layer.**

- No new section and no new `SyncKind`: each dirty publication layer is one entry
  in the existing Style section, like a file. Key
  `SyncFileKey(project_id, "<publication_id>:<node_path>")`, path
  `publications/<publication>/<map>/<folder…>/<layer>` (display names), no child
  layers. The existing tree (project → tri-state folders → checkable leaf) then gives
  per-layer selection, with the publication, map and folder rows as tri-state
  parents. The dialog code is unchanged.
- After the dialog, the selected publication items are dispatched to the loader; the
  items per publication are one publication sync
  (`20261214-0940-publication-style-sync-conflicts`): one new version per publication.
- Capture, selection and dispatch work exactly as for files: publication layers are
  captured as `StyleUploadItem`s (live source, or a style snapshot for removal/close)
  that carry a `PublicationStyleTarget` (publication id, opened version, node path),
  so nothing needs the live layer or group after capture. The removal prompt captures
  them while the layers are alive and dispatches after its deferred dialog, as for
  file groups. The pre-check and the Overwrite/Cancel prompt run at dispatch.
  Stamping the version and clearing dirty flags after the post are no-ops when the
  layers are gone.
- Removal of a publication layer or group with dirty styles triggers the removal
  prompt, like file layers.

## Consequences

- `SyncChanges.from_layers` also turns `RanaPublicationLayerRef` layers into style
  entries; `SyncDialog` is not changed.
- `select_items` keys publication items by `<publication_id>:<node_path>`;
  `dispatch_style_items` routes them to `Loader.sync_publication_styles`.

## Updates

- 2026-12-14 (task planning): replaced the planned new `SyncKind`/section by
  publication layers as style entries in the existing section.
- 2026-12-14 (analysis): publication items are captured before the dialog like file
  items. The removal prompt defers its dialog until the removal cascade is done, so
  the layers are gone by then.
