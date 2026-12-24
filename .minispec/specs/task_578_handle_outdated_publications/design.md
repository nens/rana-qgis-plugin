---
feature: task_578_handle_outdated_publications
status: planned
created: 2026-12-24
decisions:
  - ../../knowledge/decisions/20261224-1000-publication-auto-refresh-scope-opened-only.md
  - ../../knowledge/decisions/20261224-1010-publication-update-marker.md
  - ../../knowledge/decisions/20261224-1020-no-publication-polling.md
  - ../../knowledge/decisions/20261224-1030-publication-manual-refresh-confirm-close.md
  - ../../knowledge/decisions/20261224-1040-publication-batch-refresh-helper.md
  - ../../knowledge/decisions/20261224-1050-publication-refresh-enablement.md
  - ../../knowledge/decisions/20261224-1100-publication-refresh-blocked-when-unsynced.md
---

# Handle outdated publication versions in the RDC

Issue: nens/rana-qgis-plugin#578

## Overview

Publication layers opened in the layer panel are not explicitly coupled to a
publication version. Today, auto-refresh on QGIS focus-regain silently
replaces (collapses) a publication's Browser item whenever a newer version
exists — including when the user has that publication's layers open — so the
layer panel can silently diverge from what the Browser/server now think the
publication looks like, with no warning and no way to decline.

Per team discussion (Option 1 from the issue, "only manual refresh"), this
design disables that silent behavior exactly where it's risky (publications
with opened layers), replaces it with a visual "has update" marker, and makes
manual refresh the single, explicit, confirmable path to update such a
publication — including when doing so for several publications at once.

## User Stories

- As a user with publication layers open, I want QGIS regaining focus to
  never silently change what I have open, so my layer panel stays trustworthy.
- As a user, I want to see at a glance which open publications have a newer
  version available, instead of being surprised or never finding out.
- As a user, when I choose to refresh an outdated publication, I want to be
  asked to confirm before its layers are closed, and to be able to cancel.
- As a user refreshing many publications at once, I want one pass through
  simple choices (skip / close & refresh / do this for all) instead of being
  asked the same question over and over.
- As a user with unsynced changes in a publication, I want refresh to refuse
  and tell me which layers to sync first, instead of risking my edits or a
  version conflict.
- As a user, I don't want to see an enabled "Refresh" action when we already
  know there's nothing new.

## Components

### Opened-version lookup (shared)

The opened version is read per layer (`20261217-1000`): a publication's open
layers are the project layers whose `RanaPublicationLayerRef` matches its
project and publication id, wherever they sit in the layer tree (also when
moved out of the publication group). Their versions come from
`opened_publication_version(layer)`. A new helper in `layer_manager.py`
returns those layers; `set_opened_publication_version` already loops the same
way and can reuse it. "Latest version" is the cached
`RanaPublicationDataItem.latest_version` fetched on focus-regain; no new
fetches anywhere in this feature.

A publication is **outdated** when it has open layers and any of their
stamped versions differs from a known (non-`None`) `latest_version`.

### `RanaPublicationDataItem.equal()` / `is_stale_against()`

- `is_stale_against()` returns `False` when the publication has open layers,
  so `equal()` keeps (never replaces) such an item regardless of version
  mismatch; auto-refresh becomes a no-op for it. Unopened publications are
  unaffected (unchanged behavior).
- `equal()` copies a non-`None` `latest_version` from `self` onto `other`
  (alongside the existing `publication`/name copy) and re-evaluates `other`'s
  icon. `latest_version` = newest known on the server, `built_version` = what
  the children were built from; the kept item gets the new `latest_version`
  while its children and `built_version` stay as they are. Still no network
  calls in `equal()` (`20261130-1600`).

### Marker: `icon_with_badge()` + lazily built badged icon

New helper in `icons.py` composing `publications_icon` with QGIS's theme
warning icon (`/mIconWarning.svg`) into a badged `QIcon`. Built lazily on first
use (cached), not at import, because painting a `QPixmap` needs a running
`QGuiApplication`. `RanaPublicationDataItem` sets it in `equal()` when
outdated, `publications_icon` otherwise. Items are built on a worker thread, so
`__init__` does not touch the icon; `RanaPublicationsDataItem` updates its
children's icons on the GUI thread once it is `Populated`.

### Manual refresh / `confirm_and_refresh_stale_publications(scope_item)`

Replaces `RanaPublicationDataItem.full_refresh()` and the plain `refresh()`
calls on the "Publications" collection (`RanaPublicationsDataItem`) and the
Rana root (`RanaItem`) Refresh actions.
- Root and "Publications" use `refresh_publication_scope(scope_item)`: the
  helper below runs first (with `scoped=True`), then `scope_item.refresh()`
  always runs, also after Cancel. Single and multi-selected publications call
  the helper directly.
- **Classify** every loaded publication under `scope_item`: not open (no
  layer with a version stamp, `find_opened_publication_layers()`), up to
  date, blocked (outdated, with unsynced changes, `20261224-1100`), or
  outdated. Blocked publications are reported in one bar warning naming their
  unsynced layers.
- **Decide** for the outdated ones: one outdated publication → Cancel /
  "Continue and close"; several → Skip / Close & refresh / Close & refresh all
  / Skip all / Cancel (`UploadChoice`-style loop via
  `communication.custom_ask`). Cancel closes nothing, including earlier
  "Close" choices, but does not abort the rest of the refresh.
- **Apply**: remove the remaining layers and root group(s) of every
  publication chosen to close, plus Rana groups left empty above them, then
  `depopulate()` + `refresh()` each. No sync prompt can fire, since blocked
  publications are never closed. Unopened publications are rebuilt only when
  selected directly; in a scoped refresh, `scope_item.refresh()` and `equal()`
  rebuild only the stale ones.
- A single publication with open layers that are all up to date: no-op with an
  informational message.

No automatic reopen: layers can't be matched across publication versions, so
the user reopens manually from the Browser afterward.

### Refresh action enablement

"Refresh" is always enabled on a publication; triggering it classifies the
current state (see `20261224-1050`). An up-to-date open publication shows an
informational message, a blocked one shows the warning.

## Data Model

No new persisted state. Reuses:
- `PUBLICATION_VERSION_KEY` custom property on layers (source of truth, per
  `20261217-1000`).
- `RanaPublicationDataItem.built_version` / `latest_version` (in-memory).

## Open Questions

- None blocking; batch helper and marker both ride on the existing fetch and
  layer-tree removal. Revisit background polling (`20261224-1020`) only if focus-regain
  freshness proves annoying in practice.
