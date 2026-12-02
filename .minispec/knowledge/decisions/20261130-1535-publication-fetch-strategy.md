---
type: decision
id: 20261130-1535-publication-fetch-strategy
date: 2026-11-30
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
tags: [browser, publications, fetch]
participants: [engineer, implementation-agent]
---

# Publication expand fetches latest version details plus version files

## Context

A publication's latest version (`get_publication_version_details(id, latest=True)`)
contains the full `maps[] -> layers[]` tree (folders nest, layers reference a
`file_path` + `layer_in_file` + `style_id`). Layer entries do not carry the file's
data type; that requires `get_publication_version_files(id, version)`. Legacy
additionally fetched a file descriptor per layer to validate `layer_in_file`.

Browser refreshes (manual and on OS focus-regain) re-run `createChildren` on every
populated item, so per-expand cost matters.

## Options Considered

### Option A: Version details only (1 call)
- ✅ Cheapest
- ❌ No data-type icons for layers
- ❌ Cannot detect layers referencing missing files

### Option B: Version details + version files (2 calls)
- ✅ Data-type icons via `get_file_icon_name`
- ✅ Layer items carry their file dict, ready for the future "open" wiring
- ✅ Layers can be classified (file-backed / missing file / non-file layer type)
- ❌ One extra paginated call to handle errors for

### Option C: B + one descriptor per layer (legacy)
- ✅ Validates `layer_in_file`
- ❌ N calls per expand and per refocus refresh
- ❌ Not needed while "open" is not wired

## Decision

**Option B.** The publication item always shows the **latest** version
(`versions/latest`, documented in the OpenAPI spec as valid `{version}`), not the
`published_version` from the list item. The files call uses the numeric `version`
returned by the latest-version call. The version to show is held in one place on
the publication item (defaulting to latest) so selecting a version later is possible,
but no further effort is spent on that now.

Only the publication item fetches; map and folder items build their
children from the version data held by the publication item. Descriptor lookups are
deferred to open time (future ticket).

The backend is adding layer types that are not backed by a file. Having the file map
lets us explicitly distinguish such layers from file-backed layers rather than
treating them as errors.

## Consequences

- Expanding a publication costs two API calls; maps/folders cost none.
- Layer items need a way to represent "not file-backed" layers (see layer-item decision).
