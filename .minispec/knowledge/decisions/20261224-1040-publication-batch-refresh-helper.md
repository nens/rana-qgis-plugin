---
type: decision
id: 20261224-1040-publication-batch-refresh-helper
date: 2026-12-24
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
  - rana_qgis_plugin/data_items/rana_item.py
tags: [publications, refresh, ux, dialog, batch]
participants: [engineer, build agent]
---

# One reusable batch-confirm helper, wired into every manual Refresh action

Date: 2026-12-24
Issue: nens/rana-qgis-plugin#578
Builds on: 20261224-1030-publication-manual-refresh-confirm-close.md

## Context
Root (`RanaItem.refresh`, `rana_item.py:196`) and the per-project
"Publications" collection (`RanaPublicationsDataItem.actions`,
`publication_items.py:440`) both trigger QGIS's built-in cascading refresh,
which can touch many publications at once. Auto-refresh (focus-regain) calls
the exact same `refresh()` and must stay silent (decision
`20261224-1000`), so manual and automatic triggers need to diverge even
though today they share one call.

## Decision
A single reusable helper, `confirm_and_refresh_stale_publications(scope_item)`,
in two phases:

1. Walks `scope_item`'s currently-loaded descendant `RanaPublicationDataItem`
   objects already in memory (collapsing doesn't destroy them, only replacing
   via `equal()` does).
2. Classifies each by its cached `latest_version` (no fetch, see
   `20261224-1030`) against the stamps of its open layers: not open, up to
   date, blocked (unsynced, `20261224-1100`), or outdated.
3. Reports every blocked publication in one bar warning, naming the
   publications and their unsynced layers.
4. **Decide phase**: for the outdated ones, one confirmation loop. With a
   single outdated publication: Cancel / "Continue and close"
   (`20261224-1030`). With several: per publication, modeled on
   `UploadChoice` (`loader.py:216-221`), "Skip" / "Close & refresh" /
   "Close & refresh all" / "Skip all" / "Cancel" (cancel stops the whole
   batch; nothing is closed, including publications already decided). Only
   records the decision per publication; nothing is removed yet.
5. **Apply phase**: removes the root group(s) and remaining layers of every
   "close" publication, then `depopulate()` + `refresh()` each closed item.
   Because blocked publications are never closed, no sync prompt is triggered.
6. Calls `scope_item.refresh()` normally afterward for everything else (list
   changes, unopened publications, etc.), same as today. When `scope_item` is
   itself a single publication that was just closed and rebuilt, this step is
   skipped.

Wired into the manual "Refresh" action on: root (`RanaItem`), the
"Publications" collection (`RanaPublicationsDataItem`), and a single
publication (`RanaPublicationDataItem`, with `scope_item = self`, replacing
the bespoke flow from `20261224-1030` with a call into this same helper).
Focus-regain keeps calling plain `refresh()` directly, never this helper.

## Consequences
- One code path for single and batch manual refresh; no per-level
  special-casing beyond which item is passed as scope.
- No extra network requests: classification uses the cached
  `latest_version`. A publication the cache wrongly thinks is current is
  skipped; the trailing `scope_item.refresh()` fetches its new version and
  (via `equal()`, `20261224-1010`) badges it, so the user can refresh again.
- The decide/apply split means a single-publication refresh goes through the
  same two phases trivially (one decision, one removal), so `20261224-1030`'s
  single-publication behavior is this helper's N=1 case rather than a separate
  implementation.

## Updates

- 2026-12-24: the order for root and "Publications" refresh is now: the
  helper first, then `scope_item.refresh()` always
  (`refresh_publication_scope()`). Running the dialogs before the scope
  refresh keeps them from overlapping the Browser merging the refreshed
  children, which could remove an item the helper still holds (for example a
  publication deleted on the server).
- Cancel no longer aborts the whole refresh. It only means "close nothing"
  (including earlier "Close" choices in a batch); the scope refresh and the
  rebuild of unopened, explicitly selected publications still run.
- In a scoped refresh, unopened publications are not rebuilt by the helper.
  The scope refresh rebuilds only the stale ones through `equal()` /
  `is_stale_against()`, so up-to-date expanded publications are not collapsed.
  The "already up to date" message is only shown for a single selected
  publication.
- "Open" means the publication has layers with a version stamp
  (`find_opened_publication_layers()`), the same definition
  `is_stale_against()` uses. Unstamped layers are not counted.
- Closing a publication also removes the Rana groups above it that are left
  empty (shared project and `publications` groups).
