---
type: decision
id: 20261224-1010-publication-update-marker
date: 2026-12-24
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/icons.py
  - rana_qgis_plugin/data_items/publication_items.py
tags: [publications, refresh, ux, icons]
participants: [engineer, build agent]
---

# Visual "has update" marker: badged icon, driven by the opened layer stamps

Date: 2026-12-24
Issue: nens/rana-qgis-plugin#578
Builds on: 20261224-1000-publication-auto-refresh-scope-opened-only.md

## Context
With auto-rebuild disabled for publications with opened layers, the user needs
a visible signal that a newer version exists, replacing the silent
auto-refresh. `publications_icon` is a plain `QIcon(svg)`
(`rana_qgis_plugin/icons.py:32`), set via `setIcon()` on `RanaPublicationDataItem`
(`publication_items.py:479`).

## Decision
- Trigger: compare the versions stamped on the publication's open layers
  (`rana/publication_version`, read per layer as decided in
  `20261217-1000-publication-opened-version-is-layer-stamp`; layers are found by
  their `RanaPublicationLayerRef`, so layers moved out of the publication group
  count too) against `latest_version`. Outdated when any stamped version
  differs from `latest_version`. Only meaningful (and only checked) when the
  publication has open layers; reflects exactly what the user has open,
  independent of the browser item's own `built_version`.
- Appearance: a small badge overlay on the existing icon, composed at runtime
  rather than a new static asset. Add `icon_with_badge(base_icon, badge_icon)`
  to `icons.py`: renders the base `QIcon` to a `QPixmap`, paints
  `QgsApplication.getThemeIcon("/mIconWarning.svg")` scaled into the bottom-right
  corner via `QPainter`, returns a new `QIcon`. The badged publications icon is
  built lazily on first use (cached function, not a module-level constant):
  painting a `QPixmap` at import time requires a running `QGuiApplication`.
- `RanaPublicationDataItem` sets the badged icon when outdated (per the
  trigger above) and `publications_icon` otherwise, re-evaluated in `equal()`
  and when the "Publications" collection becomes populated (see Updates).
- `latest_version` means "newest version known on the server"; `built_version`
  means "version the children were built from". On focus-regain, `equal()` keeps
  the existing item and discards the fresh one that carries the newly fetched
  `latest_version`. So `equal()` copies a non-`None` `latest_version` from
  `self` onto `other` (same pattern as the existing `publication`/name copy) and
  re-evaluates `other`'s icon. In the removal pass `other` is the kept item; in
  the add pass it is a discarded fresh item, so the copy is harmless. A `None`
  (failed fetch) is not copied, so a transient error does not clear the marker.

## Consequences
- No new SVG asset to maintain; reuses QGIS's own warning glyph so it matches
  the active icon theme.
- The badge is purely visual; it does not change `equal()`'s keep/replace
  result or capabilities, only `setIcon()` and the kept item's `latest_version`.

## Updates

- 2026-12-24: the icon is no longer evaluated in `__init__`. Publication items
  are built in `RanaPublicationsDataItem.createChildren()` on a worker thread,
  where reading the project's layers and painting the badge `QPixmap` are not
  safe. The collection updates its children's icons on the GUI thread when its
  state becomes `Populated` (direct connection on `stateChanged`).
