---
type: decision
id: 20261130-1630-publication-item-paths
date: 2026-11-30
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
tags: [browser, publications, identity]
participants: [engineer, implementation-agent]
---

# Publication item paths: ids where available, position + name otherwise

## Context

`QgsDataItem.path()` must be unique among siblings. From the Rana OpenAPI spec:
publications have `id`, maps have `map_id`; folders and layers only have `name`.
Sibling names are not unique (folders, layers and maps can share names, also within
the same parent), and items can be moved and reordered on the web.

Because publication contents are always fully rebuilt on refresh
(`20261130-1600-publication-refresh-scope`), paths below a map are never used to match
old and new items; they only need to be unique.

## Options Considered

### Name-based with duplicate counters / type prefixes
- ❌ Complex (counting, escaping) and gives no stable identity under moves anyway

### Position + name (chosen)
- ✅ Unique by construction, readable when debugging
- ✅ Safe because contents are rebuilt rather than merged

## Decision

Display names are always the API `name`. Paths:

- Publications root: `<project path>/publications`
- Publication: `<root>/<publication id>`
- Map: `<publication>/<index>:<name>` (index = 0-based position in `maps[]`; name
  passed through `QgsDataItem.pathComponent()`; was `map:<map_id>`, see Updates)
- Folder / layer: `<parent>/<index>:<name>` (`index` = 0-based position in the
  parent's `layers[]`; `name` passed through `QgsDataItem.pathComponent()` so `/`
  cannot break the hierarchy)

## Consequences

- No duplicate-name handling needed.
- If the backend adds ids for folders/layers, they can replace `<index>:<name>`.

## Updates

- 2026-12-09: maps are keyed `<index>:<name>` like folders and layers
  (`20261209-1410-publication-index-keys-and-layer-segment`).
