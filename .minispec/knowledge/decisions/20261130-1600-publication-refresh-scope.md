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
- `RanaPublicationDataItem.equal()` = default (class + path) **and** same
  `published_version` and name. A changed publication is unequal, so QGIS replaces
  the whole item (new, unpopulated, collapsed); its contents are fetched fresh when
  expanded. Unchanged publications are kept untouched.
- Manual **Refresh on the publications root**: plain `refresh()` (same rule as auto).
- Manual **Refresh on a publication**: `depopulate()` then `refresh()`, so all children
  are discarded and rebuilt from a fresh fetch.
- Maps/folders are built eagerly by the publication (non-Fertile, `Populated`); no
  `equal()` overrides on map, folder or layer items.
- No "changed on Rana" marker (browser items only support name/tooltip/icon).

## Consequences

- A publication changed on the web collapses on the next refresh (auto or manual).
- Unit test: publication `equal()` detects `published_version` / name change.

## Amendment, 2026-12-01

The original decision assumed `updated_at` changes on every new publication
version. The Rana OpenAPI spec gives no such guarantee: `updated_at` has no
description and sits on the same `PublicationRead` object as `name` and
`description`, so an unrelated metadata edit could also change it, causing a
publication to be replaced (and collapse) without any content change.

A first fix compared `published_version` instead. That field is also not a
reliable "did the content change" signal: it is a nullable int on the list item
with no documented guarantee that it tracks the version actually used to build
the tree.

## Amendment, 2026-12-01 (revised twice)

`equal()` re-checks against the real latest version from
`get_publication_version_details(id, latest=True)`, compared to the version the
existing tree was actually built from (`self.built_version`, set only on a fully
successful `createChildren()`):

- An unpopulated item has nothing built that could go stale, so it is always
  kept without a network call.
- A populated item whose last build failed (`built_version is None`, which also
  covers "no published version") is always replaced, to retry.
- A populated item otherwise triggers one `get_publication_version_details` call;
  on success, it is kept only if the version matches.
- If that check itself fails (network/API error), the item is kept rather than
  wiped over a transient error.
- A name-only change does **not** force a replace: `equal()` calls `setName()`
  on the kept item and adopts the new `publication` dict, so an expanded
  publication isn't collapsed just because it was renamed on the web.

This adds one network call per populated publication on each root refresh, in
exchange for correctly detecting whether the built content is actually stale.

## Amendment, 2026-12-02

`equal()` runs on the GUI thread, so the per-publication
`get_publication_version_details` call it made could freeze the Browser on slow
networks. The version check moved to `RanaPublicationsDataItem.createChildren()`
(worker thread), which fetches only the newest version number per publication
(`GET .../publications/{id}/versions?limit=1&order_by=-version`, summary items
without maps/layers) and passes it to the new item as `latest_version`.
`equal()` is now a pure, symmetric comparison of `built_version` with the other
item's `latest_version` (QGIS calls it as both `fresh.equal(existing)` and
`existing.equal(fresh)`). An unknown `latest_version` (failed fetch) keeps the
existing item. Cost: one small request per publication on each root refresh,
including unexpanded ones, off the GUI thread.
