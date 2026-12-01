---
type: decision
id: 20261130-1600-publication-refresh-scope
date: 2026-11-30
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
tags: [browser, publications, refresh]
participants: [engineer, implementation-agent]
---

# Publication refresh: replace the whole publication when it changed

## Context

Only the publication item fetches (`20261130-1535-publication-fetch-strategy`); maps,
folders and layers have no ids (only `map_id` for maps) and can be renamed, duplicated
and moved on the web.

QGIS refresh semantics (verified in `qgsdataitem.cpp`, `QgsDataItem::refresh(children)`):
new children that are `equal()` to existing ones are discarded and the old item kept;
kept non-Fertile children are merged recursively; kept Fertile children are only
refreshed when populated and `RefreshChildrenWhenItemIsRefreshed` is set. Kept items
keep their old attributes, including their sort key, so merging by name/position
identity produces stale data or wrong order after moves.

Focus-regain refresh cascades from the root through populated items with
`RefreshChildrenWhenItemIsRefreshed` (`20260803-0811-project-refresh-triggers`).

The ticket says "All non-leaf items have a refresh context menu action".

## Options Considered

### Merge by identity (name or position based paths, `equal()` overrides)
- ✅ Preserves expanded state
- ❌ No stable identity for folders/layers; moves/reorders yield stale order/data

### Always rebuild, also on focus-regain
- ✅ Always correct
- ❌ Every return to QGIS collapses all expanded publications

### Manual rebuild; auto refresh ignores publications
- ✅ Simple, non-disruptive
- ❌ Changes inside an existing publication only show after a manual refresh

### Replace a publication whenever it changed (chosen)
- ✅ Always correct, very little code (one `equal()` override)
- ✅ Unchanged publications keep their expanded state and cost no fetches
- ❌ A changed publication collapses on auto refresh; accepted as rare (revisit later
  if it annoys users)

## Decision

- **Refresh action** only on `RanaPublicationsDataItem` and `RanaPublicationDataItem`
  (conscious deviation from the ticket wording; mention in the PR).
- `RanaPublicationsDataItem` has `RefreshChildrenWhenItemIsRefreshed`, so focus-regain
  re-fetches the publication list. `RanaPublicationDataItem` does **not**, so contents
  are never merged.
- `RanaPublicationDataItem.equal()` = default (class + path) **and** same `updated_at`
  and name. A changed publication is unequal, so QGIS replaces the whole item (new,
  unpopulated, collapsed); its contents are fetched fresh when expanded. Unchanged
  publications are kept untouched. Assumes `updated_at` changes on every new version.
- Manual **Refresh on the publications root**: plain `refresh()` (same rule as auto).
- Manual **Refresh on a publication**: `depopulate()` then `refresh()`, so all children
  are discarded and rebuilt from a fresh fetch.
- Maps/folders are built eagerly by the publication (non-Fertile, `Populated`); no
  `equal()` overrides on map, folder or layer items.
- No "changed on Rana" marker (browser items only support name/tooltip/icon).

## Consequences

- A publication changed on the web collapses on the next refresh (auto or manual).
- Unit test: publication `equal()` detects `updated_at` / name change.
