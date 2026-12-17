---
type: decision
id: 20261214-0955-publication-style-sync-post-state
date: 2026-12-14
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/layer_management/layer_dirty_flags.py
  - rana_qgis_plugin/layer_management/sync_lock.py
tags: [publications, versions, styling, sync, dirty-tracking]
participants: [engineer, implementation-agent]
---

# State after a publication style sync: stamp, per-node dirty clearing, sync-in-progress guard

## Context

After a successful sync a new publication version exists. The opened version must
become that version wherever it is stored, without marking unsynced styles as synced
(foo synced, bar not → bar stays dirty).

The file flow clears the dirty flag for every layer of a synced file
(`Loader.handle_sync_completed`), which is wrong for publications: one file can back
several publication layers with different styles.

## Decision

- **Version stamp**: `rana/publication_version` is set to the posted version on every
  layer of the publication and on its root groups. The opened version is read from the
  layer stamp; group stamps are kept in sync but not read for the base
  (`20261217-1000-publication-opened-version-is-layer-stamp`).
- **Dirty clearing per node**: `rana/style_dirty` is cleared only for layers whose
  style is in the posted version, identified by `(publication_id, node_path)`. Layers
  not selected, failed, or in a cancelled/skipped publication stay dirty; their nodes
  keep the base `style_id` in the new version.
- **Sync-in-progress guard per publication, no edit lock**: layers are not locked
  (no read-only switch, no upload badge, style edits stay possible; publication data
  is read-only anyway). While a publication's styles are syncing, an in-memory key
  `sync_key(project_id, publication_id)` (same key function as files; file and
  publication ids never collide) in `LayerLockRegistry` makes the "Sync style(s) to
  Rana" actions unavailable for all its layers and groups (versions are per
  publication: a concurrent sync of another layer would hit the 409 of the first).
  A sync dispatched from the removal/close prompt for a publication that is already
  syncing is refused with "A sync is already in progress." and its layers stay dirty.
- **Edits during the sync** (style changed between capture and post): not handled; the
  layer is cleared like the file flow does. To be fixed separately for files and
  publications (e.g. a style revision counter).
- **Browser not refreshed**: style sync does not change the publication structure.

## Consequences

- Accepted gap: the Browser publication item keeps the old version and old
  `style_id`s. Re-opening a layer from it loads the old style and resets the group
  stamp to the old version; the next sync then reports a conflict with the user's own
  version (or gets a 409). Resolved once the open-time version rule (UX/PO) exists, or
  by a manual Browser refresh.
- Known gap: a style edit made while the sync runs is marked clean.
