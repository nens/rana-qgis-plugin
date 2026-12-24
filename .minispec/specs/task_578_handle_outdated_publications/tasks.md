---
feature: task_578_handle_outdated_publications
status: planned
created: 2026-12-24
chunk_size: adaptive
total_tasks: 7
estimated_lines: 300
---

# Handle Outdated Publication Versions Tasks

## Overview

Disable auto-refresh collapsing publications with opened layers, show a
"has update" marker instead, and make manual refresh the explicit,
confirmable path to update such a publication (single or batch). Publications
with unsynced layers are blocked from refresh. See `design.md` and decisions
`20261224-1000` through `20261224-1100`.

Testing approach (all tasks): build a real layer tree with real, stamped
publication layers (as `tests/test_layer_manager.py` and
`tests/data_items/test_publication_items.py` already do), trigger real
`QAction`s, and patch only the dialog answer (`custom_ask`) and network
fetches. Assert on resulting state: groups/layers present or removed,
`built_version`, `latest_version`, the item's icon, the action's enabled state.
Do not assert that internal methods were called.

## Task List

### Foundation

#### Task 1: Open publication layers + versions helper [P]
- **Estimate:** ~25 lines + tests
- **Parallel:** Can run with Task 2
- **Files:** `rana_qgis_plugin/layer_management/layer_manager.py`,
  `tests/test_layer_manager.py` (existing; already covers
  `find_publication_root_groups` and publication refs)
- **Description:** Add `find_publication_layers(project_id, publication_id)
  -> list[QgsMapLayer]`: project layers whose `RanaPublicationLayerRef`
  matches, wherever they are in the layer tree. Add
  `opened_publication_versions(project_id, publication_id) -> set[int]`: the
  `opened_publication_version(layer)` of those layers (unstamped layers
  skipped). Make `set_opened_publication_version` reuse
  `find_publication_layers` instead of its own loop. Per `20261217-1000`, the
  layer stamp is the source; group stamps are not read.
- **Depends on:** None
- **Acceptance:** Returns layers/versions of an open publication, including a
  layer moved out of its publication group; empty for a publication with
  nothing open; layers of another publication or project are ignored; mixed
  versions are all returned.
- **Evidence:** New tests in `tests/test_layer_manager.py` pass; existing
  `set_opened_publication_version` tests still pass.

#### Task 2: Badged icon helper [P]
- **Estimate:** ~25 lines + tests
- **Parallel:** Can run with Task 1
- **Files:** `rana_qgis_plugin/icons.py`, `tests/test_icons.py` (new; no icon
  tests exist yet)
- **Description:** Add `icon_with_badge(base_icon: QIcon, badge_icon: QIcon)
  -> QIcon`: renders `base_icon` to a `QPixmap`, paints `badge_icon` scaled
  into the bottom-right corner via `QPainter`, returns a new `QIcon`. Add a
  cached `publications_update_icon() -> QIcon` that builds
  `icon_with_badge(publications_icon,
  QgsApplication.getThemeIcon("/mIconWarning.svg"))` on first use. No
  module-level painting: a `QPixmap` needs a running `QGuiApplication`.
- **Depends on:** None
- **Acceptance:** `icon_with_badge` returns a non-null icon whose rendered
  pixmap differs from the base icon's in the bottom-right corner and matches
  it elsewhere; `publications_update_icon()` returns the same object on
  repeated calls; importing `icons` paints nothing.
- **Evidence:** Tests compare rendered `QImage` pixels.

### Core: marker + enablement

#### Task 3: Keep open items, update marker in `equal()`, gate Refresh
- **Estimate:** ~70 lines + tests
- **Files:** `rana_qgis_plugin/data_items/publication_items.py`,
  `tests/data_items/test_publication_items.py` (existing; `test_equal_*` at
  ~787-866)
- **Description:**
  - Add `RanaPublicationDataItem.is_outdated() -> bool | None`: `None` when
    nothing is open or `latest_version` is `None`; else whether any of
    `opened_publication_versions()` differs from `latest_version`.
  - `update_icon()`: badged icon when `is_outdated()` is `True`,
    `publications_icon` otherwise. Call it in `__init__`.
  - `is_stale_against()` returns `False` when the publication has open layers,
    so `equal()` keeps it regardless of version.
  - `equal()` (only when returning `True`): copy a non-`None`
    `self.latest_version` onto `other`, then `other.update_icon()`. Keep the
    symmetric contract and the no-network constraint (`20261130-1600`).
    Verify in QGIS that the Browser repaints the icon of the kept item; if not,
    emit `dataChanged`.
  - `actions()`: REFRESH disabled only when `is_outdated()` is `False`.
- **Depends on:** Task 1, Task 2
- **Acceptance:** A populated, open item at v3 refreshed against a fresh item
  with `latest_version=4` is kept, keeps `built_version=3`, gets
  `latest_version=4` and the badged icon, and Refresh is enabled. A fresh item
  with `latest_version=None` doesn't clear an existing badge. Open and up to
  date: plain icon, Refresh disabled. Unopened outdated publication is still
  replaced as before.
- **Evidence:** New and updated `test_equal_*` tests pass, driven through
  `equal()` in both directions (as QGIS calls it) with real stamped layers;
  `test_equal_does_no_network_calls` still passes.

### Core: refresh flow

#### Task 4: Single-publication refresh (classify, block, confirm, close)
- **Estimate:** ~70 lines + tests
- **Files:** `rana_qgis_plugin/data_items/publication_refresh.py` (new),
  `rana_qgis_plugin/data_items/publication_items.py`,
  `tests/data_items/test_publication_refresh.py` (new)
- **Description:** `confirm_and_refresh_stale_publications(scope_item)` for a
  single `RanaPublicationDataItem`, using the cached `latest_version` (no
  fetch):
  - nothing open: `depopulate()` + `refresh()` (unchanged behavior);
  - open and up to date: informational message, nothing else;
  - open with unsynced layers (`Loader.unsynced_layer_names`): bar warning
    naming them, nothing else (`20261224-1100`);
  - outdated: `custom_ask` Cancel / "Continue and close"; on Continue remove
    the root group(s) (`find_publication_root_groups`) and any remaining
    layers from `find_publication_layers`, then `depopulate()` + `refresh()`.
    No automatic reopen.
- **Depends on:** Task 3
- **Acceptance:** Cancel leaves layers, groups and item untouched. Continue
  removes all of the publication's layers (also one moved out of its group)
  and its groups, leaves other publications' layers alone, and rebuilds the
  item. A dirty layer blocks: nothing removed, warning names the layer, no
  dialog shown.
- **Evidence:** Tests with a real layer tree and real dirty flags; only
  `custom_ask` and publication fetches patched.

#### Task 5: Batch classify/decide/apply
- **Estimate:** ~60 lines + tests
- **Files:** same as Task 4
- **Description:** Extend the helper to accept a collection scope (root
  `RanaItem` or `RanaPublicationsDataItem`): walk the loaded descendant
  `RanaPublicationDataItem`s, classify each as in Task 4, report all blocked
  publications in one bar warning, then run the **decide** loop for the
  outdated ones (one outdated: Task 4's two buttons; several: Skip / Close &
  refresh / Close & refresh all / Skip all / Cancel, recording only), then
  **apply**: remove each "close" publication's groups and layers,
  `depopulate()` + `refresh()` each, and finally `scope_item.refresh()`
  (skipped when the scope is a single publication that was rebuilt).
- **Depends on:** Task 4
- **Acceptance:** With three outdated open publications, "Skip" then "Close &
  refresh all" closes the second and third only. "Cancel" at the second
  publication closes nothing, including the first already decided. Two dirty
  publications produce one warning naming both and no dialog for them.
- **Evidence:** Tests with a real layer tree; scripted `custom_ask` answers.
  Correction: the "already up to date" info bar condition was a dead check
  (`len(publications) == 0 and len(up_to_date) > 0`); it now fires for exactly
  one publication that is up to date (`len(publications) == 1 and up_to_date`).
- **Status:** Complete (user reviewed/approved the batch flow; up-to-date
  informational reporting adjusted to single-publication mode only).
  - Python compilation of the changed source/test files and `git diff --check`
    passed.
  - Targeted pytest unavailable in this environment due to missing
    `pyplugin_installer`.

### Integration

#### Task 6: Wire into the three Refresh actions
- **Estimate:** ~30 lines + tests
- **Files:** `rana_qgis_plugin/data_items/publication_items.py`,
  `rana_qgis_plugin/data_items/rana_item.py`,
  `tests/data_items/test_publication_items.py` (replace
  `test_refresh_action_depopulates_then_refreshes` and
  `test_publications_refresh_action_calls_refresh`),
  `tests/data_items/test_rana_item.py` (new; no `RanaItem` tests exist yet)
- **Description:** Point the REFRESH `QAction` on `RanaPublicationDataItem`,
  `RanaPublicationsDataItem` and the "Refresh" action on `RanaItem` at
  `confirm_and_refresh_stale_publications(self)`. Remove `full_refresh()`.
  Focus-regain's `root_item.refresh()` (`rana_qgis_plugin.py`) stays
  untouched.
- **Depends on:** Task 5
- **Acceptance:** Triggering Refresh from each of the three menus on a scope
  holding an outdated open publication shows the confirm dialog and, on
  Continue, removes its layers; focus-regain behavior is unchanged.
- **Evidence:** Tests trigger the real `QAction`s and assert on the layer tree
  and dialog answers (patched `custom_ask` only), not on which method was
  called.

### Polish

#### Task 7: Manual test pass + edge-case cleanup
- **Estimate:** ~20 lines
- **Files:** none fixed; whatever small cleanup surfaces during manual testing
- **Description:** Walk through the manual test paths below in QGIS, fix any
  small issues found (e.g. icon not repainting, stale tooltip text), and note
  the manual test paths in the PR description.
- **Depends on:** Task 6
- **Acceptance:** Manual test paths pass; no regressions in existing
  publication-related automated tests.
- **Evidence:** `pytest` full run green; manual walkthrough notes recorded.

## Manual Test Paths

- Open a publication's layers, create a new version on the web, regain QGIS
  focus: item stays open/unchanged, badge icon appears, Refresh stays
  enabled.
- Same, but with the publication item collapsed/never expanded in the Browser:
  badge still appears.
- Right-click that publication → Refresh → Cancel: nothing changes.
- Right-click that publication → Refresh → Continue and close: its layers and
  groups close (also a layer moved out of its group), browser item rebuilds at
  the new version, badge is gone.
- Edit the style of one of its layers, then Refresh: warning names the layer,
  nothing closes, no dialog.
- Open layers from three publications, all with new versions; right-click the
  "Publications" folder → Refresh: Skip / Close & refresh all / Cancel behave
  as described; dirty publications are listed in one warning.
- Open publication that is up to date: Refresh is enabled and reports
  "already up to date"; with an unsynced style edit it still reports up to
  date, without the unsynced warning.
- Root and "Publications" → Refresh: the lists update (new/deleted
  publications, projects), expanded up-to-date unopened publications are not
  collapsed, and Cancel in the dialog still refreshes the item.
- Batch Refresh: Skip, Close, Close for all, Skip for all and Cancel; Cancel
  closes nothing, including earlier "Close" choices.
- Closing the last open publication of a project removes the emptied project
  and `publications` groups; a second open publication keeps them.
- No "QPixmap … outside the GUI thread" warning in the log when the badge
  appears.
- A publication with no opened layers: focus-regain and manual Refresh both
  behave exactly as before (silent rebuild, no prompts).

## Notes

- No new persisted state; reuses the per-layer `PUBLICATION_VERSION_KEY`,
  `find_publication_root_groups`, `custom_ask` and
  `Loader.unsynced_layer_names`.
- No new network requests; everything uses the cached `latest_version`
  (`20261224-1020`, `20261224-1030`).
- No automatic reopen after a refresh close (`20261224-1030`); users reopen
  manually from the Browser.

## Progress
- [x] Task 1: Open publication layers + versions helper
  - Evidence: targeted test suite passed (112 passed), approved by user. Not re-run in this environment (local Python lacks QGIS; `docker compose run --rm qgis pytest tests/test_layer_manager.py` terminated without a summary).
- [x] Task 2: Badged icon helper
  - Evidence: docker targeted tests passed (4 passed) for `tests/test_icons.py`. Covers pixel-level badge placement in the bottom-right corner, transparent base handling, and caching of `publications_update_icon()`. The module-level cache assignment uses an explicit `global` declaration, with an inline comment explaining why.
- [x] Task 3: Keep open items, update marker in `equal()`, gate Refresh
  - Evidence: targeted QGIS tests passed (79 passed). `git diff --check` passed. Manual testing approved by user: paths 1-4 passed with no issues (1: opened publication opens normally; 2: opened outdated shows the update badge and layers are retained; 3: opened and up to date shows plain icon with Refresh disabled; 4: unopened behavior unchanged). The inline comment explaining that a transient unknown fetch must not erase the known `latest_version` is included in `publication_items.py`.
- [x] Task 4: Single-publication refresh (classify, block, confirm, close)
  - Evidence: Python compilation passed for `publication_items.py` and `test_publication_items.py` before the later move/refactor. `git diff --check` passed. Targeted pytest was unavailable in this environment due to missing `pyplugin_installer`, so tests were not run in the final environment. The user reviewed and approved the revised collection-oriented function API. `publication_refresh.py` was removed; changes are in `publication_items.py` and `tests/data_items/test_publication_items.py` only.
  - Manual testing: UI paths for the single-publication Refresh action (up to date, outdated with/without unsynced layers, and unopened) need manual confirmation in QGIS.
- [x] Task 5: Batch classify/decide/apply
- [x] Task 6: Wire into the three Refresh actions
  - Evidence: Python compilation passed for all five touched files; `git diff --check` passed; pre-commit (ruff check, ruff format, mypy) passed. Targeted pytest was unavailable in this environment due to missing `pyplugin_installer`, so tests were not run. Approved extensions included: immediate icon repaint via `updateIcon()` plus icon updates after refresh and sync; multi-select Refresh for publication selections (`confirm_and_refresh_stale_publications` over selected publications); Refresh enabled unconditionally on single publications. The user manually verified batch actions and badge repaint.
  - Known gap: the root "Refresh" action on `RanaRootDataItem` has no automated test that triggers the real `QAction` and asserts on the layer tree; it is covered by manual testing only.
- [x] Task 7: Manual test pass + edge-case cleanup
  - Evidence: user manually verified the batch Refresh actions (Skip / Close & refresh all / Cancel on the Publications folder) and badge repaint. No edge-case cleanup was needed beyond the Task 6 extensions. Manual paths not explicitly verified by the user: focus-regain with a collapsed/never-expanded item, single-publication Refresh Cancel and Continue-and-close (including a layer moved out of its group), style-edit warning, up-to-date Refresh disabled, and unopened publication behavior. Full `pytest` run not performed in this environment (local Python lacks QGIS; `pyplugin_installer` missing), so no automated test evidence is claimed for this task.
  - Documentation: `doc/layer_management.md` updated to describe per-layer `rana/publication_version`, the badge and Refresh behavior, batch choices, and that layers are not reopened automatically after a refresh close.
- [x] Review fixes (commit `d2c47bcc`, after reviewing the branch against `native_datasource`)
  - Root and "Publications" Refresh use `refresh_publication_scope()`: the helper runs first with `scoped=True`, then the item itself is always refreshed. Cancel only means "close nothing". Unopened publications are left to the scope refresh (`equal()`), so up-to-date ones are no longer collapsed.
  - Publication icons are no longer set in `__init__` (worker thread); `RanaPublicationsDataItem` updates them on the GUI thread once `Populated`.
  - "Open" means layers with a version stamp everywhere (`find_opened_publication_layers()`).
  - Closing a publication also removes emptied Rana ancestor groups (`remove_publication_groups()`).
  - The version is checked before unsynced changes, so only outdated publications can be blocked.
  - Decisions 1010, 1040, 1050 and 1100, `design.md` and `doc/layer_management.md` updated. Decision 1050 now records that Refresh is always enabled.
  - Left as is by user decision: "already up to date" when `latest_version` is unknown (network errors only), badge size, badge not re-evaluated on manual layer add/remove.
  - Evidence: full suite in docker green (`docker compose run --rm qgis pytest tests`: 1152 passed, 2 skipped); pre-commit (ruff check, ruff format, mypy) passed. A final review pass found no medium-or-higher issues. The user manually tested the updated paths above in QGIS, which closes the manual-testing gaps noted under Tasks 4, 6 and 7.
