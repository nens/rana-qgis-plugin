---
feature: fix_597_remove_on_open
status: planned
created: 2026-12-22
decisions:
  - 20261222-1200-version-check-then-dialog-two-phases
  - 20261222-1400-reopen-changed-file-block-or-confirm
---

# Re-opening a dirty layer prompts sync (#597)

## Overview
Re-opening a layer downloads the file over the local GeoPackage and replaces
the existing layer, which fires the layer-removal sync prompt mid-open.
Fixed in two independently reviewable phases. The interaction for changed
files is deliberately minimal; UX will revisit it.

## Phase 1: skip download when versions match
- Add an optional `file_ref` to `RanaFileLayerRef` (`rana/file_ref` property),
  stamped when a layer is opened and updated after a successful data upload of
  that file (`finish_file_upload` returns the new `ref`).
- In `open_in_qgis`, after duplicates are merged and locked files are skipped,
  classify each project-file request (`OpenFileRequest`,
  `OpenVectorFileRequest`; schematisations, scenarios and publications are
  untouched). Fetch the latest ref via `get_tenant_project_file_history_page`
  (`limit=1`), then the file details via `get_project_file_details(project,
  path, ref)`. Put the ref on `file_item` so `RanaFileDownloader` downloads
  exactly that version.
- Compare with the `file_ref` of the file's open layers:
  - No open layers: download as before.
  - All equal and local file exists: open from the local copy, no download.
    A layer already in the group with the same name and source is left in place.
  - Different, or any open layer without `file_ref`: changed (phase 2). Until
    phase 2 lands: download as before.
- Lookup failure: fall back to downloading as before.
- Tests: classification (no open layers, equal, different, no stamp, missing
  local file, lookup failure); no download task when equal; existing layer kept.

## Phase 2: changed files — block or confirm
- Changed file with any open layer of that file dirty (data or style, via
  `collect_dirty_file_groups`): block. Skip the file; one bar warning for all
  blocked files naming the dirty layers ("sync or discard first").
- Changed file without dirty layers: confirm. One modal dialog per request
  listing every such file and its open layers. Yes: add the file's open
  layers to its request (vector: extra children by `layer_id`; raster: the
  file is one layer), then download; replaced layers are clean so no sync
  prompt fires. No: abort the whole request.
- No sync or removal is started by the open itself.
- Tests: dirty lookup per file (incl. other layers of the file), block,
  confirm Yes/No, request expansion, batch with mixed outcomes.

- Same version with a requested, already-open layer that has unsynced changes
  (vector: the requested layers; whole file: all open layers): block with the
  same warning, so nothing is silently kept or replaced. A dirty `foo` does not
  block opening `bar`.

## Out of scope
Upload conflict handling, `legacy/`, publications (separate ticket),
syncing from the open flow, per-layer choices.

## Open Questions
- ASSUMED: history is newest first (the plugin's history dialog shows server order unsorted, consistent with this; not verified against the live API, spec is silent). Revisit if the wrong version is ever opened.
- DECIDED: `rana/file_ref` is stamped per layer (not on the group). After a successful data upload the ref of the file's layers is updated to the upload's new ref, or the next open sees a "newer" version (our own).
- DECIDED: publications already pin a specific ref (`publication_items.py:596`,
  the only `OpenPublicationLayerRequest` construction site) and do not go
  through the classification.
- Main-thread network: two synchronous calls per file (history + stat), up to
  100 for a 50-file batch, on top of the existing synchronous `resolve_url`.
  Accepted for now; move into a worker if opens feel slow.
- Layers opened before this feature have no stamp: the first open after
  upgrading treats their file as changed (confirm or block once).

- Follow-up (not part of #597): `open_file` guards `capture_raster_baseline`
  itself because `layer_manager` cannot import `raster_dirty_evaluator`
  (circular import via `file_fingerprint`/`layer_dirty_flags`). Breaking that
  cycle would let the opener capture the baseline for new layers only.

## Manual testing
- Open a layer, edit and save it, open it again: blocked with a warning, edits kept, no prompt.
- Open `bar` while `foo` of the same file is edited (same version): bar opens (read from the local file), foo keeps its edits.
- Change the file on the server, then open a layer of it:
  - with an edited open layer: blocked, warning names it;
  - without edits: confirm dialog lists the open layers; Yes refreshes all, No does nothing.
- Batch (folder) open with a mix of the above: one warning, at most one dialog.
