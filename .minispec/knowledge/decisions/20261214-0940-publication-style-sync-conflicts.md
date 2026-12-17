---
type: decision
id: 20261214-0940-publication-style-sync-conflicts
date: 2026-12-14
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/loader.py
  - rana_qgis_plugin/utils/api.py
tags: [publications, versions, styling, sync, conflicts]
participants: [engineer, implementation-agent]
---

# Publication style sync: pre-check + 409 guard, Overwrite/Cancel per publication

## Context

Syncing styles creates a new publication version (`POST .../versions`) from the opened
version (`20261217-1000-publication-opened-version-is-layer-stamp`) with the new
`style_id`s. Someone else may have created a newer version since it was opened.

API facts (Rana spec):
- No optimistic-concurrency field (no base version, If-Match or ETag).
- `POST .../versions` returns 409 "Conflict" with a `PublicationVersionConflict`
  detail (`version`, `created_at`, `created_by_id`, `created_by_name`).
- `GET .../versions/latest` returns `version`, `created_at`, `creator`.

Legacy always built on the latest version (no opened-version comparison), and its 409
retry re-posted the same number forever (`legacy/loader.py:1464-1480`).

## Options Considered

### Option A: One Overwrite/Cancel prompt per conflicting publication
- ✅ Simple; the same prompt serves the pre-check and the 409 case
- ❌ Several conflicts give several prompts (rare)

### Option B: One combined prompt (Overwrite all / Cancel all)
- ❌ All-or-nothing; a 409 after upload still needs a per-publication prompt

### Option C: Per publication with "all" variants (like file conflicts)
- ❌ More buttons than needed

## Decision

**Option A.** Per publication:

1. **Pre-check** (main thread, before any upload): fetch the latest version. If
   `latest > opened`, ask "Overwrite / Cancel", naming who created the latest version
   and when, and explaining that the new version is built from the opened version, so
   changes made in between are not in it (they stay in the version history).
   Cancel skips this publication; others in the same sync continue.
2. Upload the styles, then post version `opened + 1` (or `latest + 1` after Overwrite),
   with the content of the opened version plus the new style ids.
3. On **409** (someone published between check and post): show the same prompt with
   the 409 details. Overwrite re-fetches the latest number and posts `latest + 1`;
   Cancel skips. Never retry with the same number.

No merging of divergent versions.

## Consequences

- A skipped/cancelled publication keeps its layers dirty and its version stamp.
- Styles of a publication cancelled after a 409 were already uploaded; they are
  unreferenced on the server (acceptable; no delete endpoint used).
