---
feature: auto-add-projects-option
status: planned
created: 2026-12-18
chunk_size: adaptive
total_tasks: 5
estimated_lines: 330
---

# Optional auto-add of new projects (#569) Tasks

## Overview
Implements `design.md`: global `auto_add_projects` setting (default True),
explicit per-project visibility store stamped on first sight, and UI checkboxes.
The new store is added next to the old one first, consumers are switched one by
one, and the old store is removed last, so each task leaves the plugin working.

## Task List

#### Task 1: New setting and visibility store (additive)
- **Estimate:** ~70 lines (incl. tests)
- **Files:** `rana_qgis_plugin/utils/settings.py`, `tests/utils/test_settings.py`
- **Description:** `auto_add_projects()` / `set_auto_add_projects()` (QgsSettings bool, default True). New `project_visibility.json` store, per-scope `{project_id: bool}`: `get_project_visibility`, `set_project_visibility`, `stamp_new_projects(base_url, tenant_id, ids, default)`. Old hidden-projects functions untouched.
- **Depends on:** None
- **Acceptance:** Unlisted ids stamped with default; existing entries never overwritten; scopes isolated; malformed file tolerated.
- **Evidence:** `pytest tests/utils/test_settings.py` passes.

#### Task 2: Browser stamping (bridge)
- **Estimate:** ~15 lines
- **Files:** `rana_qgis_plugin/data_items/rana_item.py`
- **Description:** `createChildren` stamps unlisted ids with `auto_add_projects()` and lists a project only if it is not in the old hidden set and its new entry is True. The old-hidden-set condition is a temporary bridge removed in Task 3. "Don't show this project" moves to Task 3 (must change together with the dialog).
- **Depends on:** Task 1
- **Acceptance:** No visible behavior change with default settings.
- **Evidence:** Full unit suite passes.

#### Task 3: Selection dialog + checkbox
- **Estimate:** ~120 lines (incl. tests)
- **Files:** `rana_qgis_plugin/widgets/projects_selection_dialog.py`, `tests/widgets/test_projects_selection_model.py`
- **Description:** Browser filter drops the old-hidden-set bridge; `project_item.hide_project` / "Don't show this project" writes an explicit False entry (add `hide_project` on the new store, replacing the old one). Model uses explicit visibility (unlisted rows follow current default); `accept()` saves entries. Add "Show new projects automatically" checkbox, saved on OK only.
- **Depends on:** Task 1
- **Acceptance:** OK persists toggles and checkbox; Cancel persists nothing.
- **Evidence:** `pytest tests/widgets` passes; manual dialog check.

#### Task 4: Settings dialog checkbox [P with Task 3]
- **Estimate:** ~30 lines
- **Files:** `rana_qgis_plugin/widgets/settings_dialog.py`
- **Description:** Checkbox + help text ("only affects projects first seen afterwards"), saved on accept.
- **Depends on:** Task 1
- **Acceptance:** Value round-trips through QgsSettings.
- **Evidence:** Manual; unit tests and pre-commit pass.

#### Task 5: Remove old store, update e2e
- **Estimate:** ~80 lines
- **Files:** `rana_qgis_plugin/utils/settings.py`, `tests/utils/test_settings.py`, `e2e/test_plugin.py`
- **Description:** Delete `hidden_projects*`, `get/set/hide/unhide_hidden` functions and their tests. In `e2e/test_plugin.py::test_select_projects` replace `set_hidden_projects(..., set())` in `finally` with clearing the new store and restoring `auto_add_projects`. Existing assertions should hold unchanged. **Extend `test_select_projects`** (not a new test) with an auto-add-off continuation: set `auto_add_projects` False, create a 4th project, refresh -> not listed; open Select projects -> shown unchecked; check + OK -> listed. The 4th project joins the `finally` cleanup; the setting restore there is essential.
- **Depends on:** Tasks 2, 3
- **Acceptance:** No references to old store remain (`grep`).
- **Evidence:** Unit tests pass; e2e runs in CI.

## Notes
- No migration of `hidden_projects.json` (unreleased).
- E2E: permission granted to extend `test_select_projects` (see task 5).
- Manual UI paths: Browser expand, Settings dialog, Select projects dialog, Don't show this project, tenant switch.

## Progress
- [x] Task 1
- [x] Task 2
- [ ] Task 3
- [ ] Task 4
- [ ] Task 5
