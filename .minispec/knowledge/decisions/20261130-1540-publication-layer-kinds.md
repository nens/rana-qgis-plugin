---
type: decision
id: 20261130-1540-publication-layer-kinds
date: 2026-11-30
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
tags: [browser, publications, layers]
participants: [engineer, implementation-agent]
---

# Publication layers: one item, missing files shown, nothing hidden

## Context

With the version files fetched (see `20261130-1535-publication-fetch-strategy`), each
non-folder entry in a publication map is one of:

1. File-backed, file present in version files (normal case)
2. `file_path` set but not present in version files (backend inconsistency)
3. Not file-backed (new backend layer types, shape not yet final)

Legacy silently skipped case 2 and had no case 3.

## Options Considered

### Option A: Show all as layer items, distinct icon + tooltip per kind
- ✅ Tree matches the web; nothing hidden
- ✅ Single layer item class with a small kind discriminator
- ❌ Open must be disabled for kinds 2 and 3

### Option B: Case 2 as `QgsErrorItem`, case 3 as normal item
- ✅ Reuses QGIS error item
- ❌ Error item does not carry a layer name/actions nicely

### Option C: Skip case 2, show case 3 as in A
- ✅ Simplest
- ❌ Tree silently diverges from the web

## Decision

**Option A**, chosen as a starting point because it is easy to change later, but
**only for kinds 1 and 2**:

- Kind 1: icon via `get_file_icon_name(file["data_type"])`; item keeps the file dict;
  offers "Open".
- Kind 2: warning icon, tooltip "File not found"; **no "Open" action**, now and after
  "open" is wired (there is nothing to open).

Kind 3 is dropped for now: the OpenAPI spec (`Layer-Output`) requires `file_path`
and only knows `type` values `"layer"` and `"folder"`. It will be added when the
backend actually ships non-file layer types.

## Consequences

- "Open" is only offered for kind 1 (also while it is still a placeholder). Bulk
  actions ("Open all", "Open all maps") must skip kind 2 layers once wired.
- Adding non-file layer types later means extending the classification and adding a
  presentation for them.
