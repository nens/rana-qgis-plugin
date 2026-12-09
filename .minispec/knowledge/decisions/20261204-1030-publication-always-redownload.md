---
type: decision
id: 20261204-1030-publication-always-redownload
date: 2026-12-04
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/loader.py
tags: [publications, download, cache]
participants: [engineer, implementation-agent]
---

# Publication open always re-downloads data and style

## Context

Investigation (2026-12-04): neither legacy nor the native file flow reuses cached
downloads. `BaseDownloader.download_file` (`workers/download.py:244`) always calls
`download_url`, which overwrites the target; no ETag/`last_modified`/descriptor check
precedes it. `last_modified` is stored in QSettings for upload conflict detection only.
The single exception is the scenario-results "Download again / Continue / Cancel"
prompt.

## Options Considered

### Option A: Always re-download
- ✅ Simple, consistent with files and legacy, always correct
- ❌ Large rasters re-downloaded on every open

### Option B: Reuse data when stored `last_modified` matches
- ✅ Fast re-opens
- ❌ Marker storage + atomic writes needed

## Decision

**Option A.** Minimal first; reuse is a possible later optimisation (Option B sketch:
compare `file.last_modified` from version files with a value stored at download time,
always refetch the style).

## Consequences

- Scenarios keep their existing "file exists" prompt behaviour.
