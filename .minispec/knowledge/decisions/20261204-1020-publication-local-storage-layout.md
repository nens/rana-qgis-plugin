---
type: decision
id: 20261204-1020-publication-local-storage-layout
date: 2026-12-04
status: superseded
supersedes: null
superseded_by: 20261208-1010-publication-open-one-download-per-file
impacts:
  - rana_qgis_plugin/utils/local_paths.py
  - rana_qgis_plugin/workers/download.py
tags: [publications, download, cache]
participants: [engineer, implementation-agent]
---

# Publication downloads use the legacy layout (mirrors the publication tree)

## Context

Opened publication layers need local copies of their files and styles. The Files tree
stores under `<cache>/<slug>/files/<parent>/<stem>/<name>`. Legacy publications use
`get_local_publication_file_path(slug, file_id, publication_tree)`
→ `<cache>/<slug>/publications/<*publication_tree>/<stem>/<name>`; the existing
native `PublicationFileDownloadContext` (`workers/download.py`) already uses it.
Styles are extracted as sidecar `.qml` next to the data.

## Options Considered

### Option A: Share the Files-tree cache path
- ✅ One download overall
- ❌ Opening a publication overwrites files possibly edited (unsynced) via Files tree

### Option B: Per publication, keyed by file id; styles per node
- ✅ Isolated; one download per file per publication; no style collisions
- ❌ New layout/code

### Option C: Legacy layout (mirrors map/folder tree)
- ✅ Already implemented (`get_local_publication_file_path`,
  `PublicationFileDownloadContext`); isolated from Files-tree edits
- ✅ Sidecar styles cannot collide across different maps/folders (different dirs)
- ❌ A file used in several maps/folders is downloaded once per location
- ❌ Local paths change when a map/folder is renamed on the web (orphaned copies)

## Decision

**Option C.** Reuse the existing path helper and download context.

## Consequences

- No new path logic. Orphaned copies after web renames are accepted.
- Residual collision: the same file twice in the same folder with different
  `style_id`s shares a sidecar; last download wins. Accepted as an edge case.
