---
type: decision
id: 20261224-1030-publication-manual-refresh-confirm-close
date: 2026-12-24
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
  - rana_qgis_plugin/layer_management/layer_manager.py
tags: [publications, refresh, ux, dialog]
participants: [engineer, build agent]
---

# Manual refresh: confirm, then close via the existing close path

Date: 2026-12-24
Issue: nens/rana-qgis-plugin#578
Builds on: 20261224-1000-publication-auto-refresh-scope-opened-only.md,
20261224-1010-publication-update-marker.md

## Context
`RanaPublicationDataItem.full_refresh()` (`publication_items.py:688-691`)
currently always does `depopulate()` + `refresh()` unconditionally. With
auto-rebuild disabled for opened+stale publications, manual refresh becomes
the only path to update them, and must not silently discard the opened
layers' state.

## Decision
`full_refresh()` is replaced by logic that first checks whether the
publication has open layers (found by their `RanaPublicationLayerRef`, see
`20261217-1000-publication-opened-version-is-layer-stamp`):

- **No open layers**: unchanged behavior, always `depopulate()` + `refresh()`.
- **Open layers, same version** (every open layer's stamp == cached
  `latest_version`): no-op; inform the user it's already up to date (no layer
  disruption, no browser rebuild).
- **Open layers with unsynced changes**: blocked, per
  `20261224-1100-publication-refresh-blocked-when-unsynced`. Nothing is closed
  or rebuilt; the dirty layers are named in a warning.
- **Open layers, newer version available, nothing unsynced**: ask Cancel /
  "Continue and close" via `custom_ask` (same helper as
  `confirm_publication_overwrite`).
  - Cancel: nothing happens, item and layers untouched.
  - Continue: remove the publication's root group(s)
    (`find_publication_root_groups`) and any of its layers outside those
    groups. Since nothing is unsynced, no sync prompt fires. Then
    `depopulate()` + `refresh()` to rebuild the browser subtree against the
    new version.
  - No automatic reopen: the plugin cannot match layers between publication
    versions (no stable identity), so re-adding the same leaves is not
    attempted. The user reopens from the Browser afterward. (A "fully-open
    publication" special case that reopens automatically was considered and
    rejected as not worth the complexity for now.)
- The decision uses the cached `latest_version` (fetched on focus-regain), no
  fetch on click. Refresh is disabled when the cache says "up to date"
  (`20261224-1050`), and versions only go up, so a fresh fetch could only
  confirm what the cache already says when Refresh is enabled.

## Consequences
- One new confirm dialog, reusing the existing `custom_ask` pattern.
- Closing never starts a sync: no style sync can be posted against a version
  older than the server's latest from this flow.
- Users must sync or discard by hand before refreshing a publication they
  edited, and must reopen it manually afterward.
