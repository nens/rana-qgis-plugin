---
type: decision
id: 20261204-1010-publication-style-sync-base-version
date: 2026-12-04
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/loader.py
tags: [publications, styling, sync, versioning]
participants: [engineer, implementation-agent]
---

# Style sync builds the new publication version from the opened version (legacy)

## Context

A publication style sync (`20261204-1000-publication-style-sync-target`) creates a
new publication version containing the updated `style_id`(s). It must choose a base
version to copy.

## Options Considered

### Option A: Patch the latest version
Locate nodes in the latest version, set `style_id`, POST latest+1, retry on 409.
- ✅ Never drops concurrent web edits; no prompt
- ❌ Fails for nodes moved/removed on the web; more new logic

### Option B: Opened version, ask when stale
- ✅ Explicit
- ❌ "Overwrite" still drops changes; prompts during sync-on-close

### Option C: Legacy — copy the opened version, number it latest+1
- ✅ Matches legacy; simple; node lookup is in the version the layer came from
- ❌ Publication changes made (on the web or by others) after opening are
  silently reverted by the new version

## Decision

**Option C (legacy behaviour)**, chosen by the engineer. On a 409 (version number
taken between fetch and POST) ask whether to save on top of the newer version; on yes
re-fetch latest and POST latest+1 (legacy asked too, but retried the same number).

## Consequences

- The opened version is stored once, on the publication group, and is overwritten
  by each later open (`20261204-1100`, legacy behaviour). Layer refs carry the
  publication id and the node name path.
- Accepted risk: concurrent publication changes made after opening are reverted.
  Revisit (Option A) if this bites in practice.
- After a successful sync the publication group's version is bumped to the new
  version; otherwise a later sync would revert the style just synced.
