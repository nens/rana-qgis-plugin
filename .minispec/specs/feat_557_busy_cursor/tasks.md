---
feature: feat_557_busy_cursor
status: planned
created: 2026-12-03
chunk_size: adaptive
total_tasks: 7
estimated_lines: 190
---

# Busy Cursors Tasks

## Overview
Share `busy_cursor()` in `utils/generic.py` and apply it to blocking API calls (issue #557).
Design: `design.md`. Decision: `20261203-1000-shared-busy-cursor`.

## Model guide
All tasks use haiku 5.5 except Task 6 (sonnet 5.5), where a wrap that spans a confirmation/name-input
dialog is the one plausible mistake. For Tasks 1, 3 and 4 the instructions below state the pitfalls explicitly.

## Task List

### Foundation

#### Task 1: Move busy_cursor to utils/generic.py and replace existing copies
- **Model:** haiku 5.5 (pitfall: the test needs a QApplication to check `QApplication.overrideCursor()`; review the test)
- **Estimate:** ~50 lines
- **Files:** `rana_qgis_plugin/utils/generic.py`, `rana_qgis_plugin/simulation/rana_folder_picker.py`, `rana_qgis_plugin/widgets/info_dialog.py`, `rana_qgis_plugin/loader.py` (~2023), `tests/utils/test_generic.py`
- **Description:** Add `busy_cursor()` context manager; delete the folder-picker copy and import the shared one; replace inline set/restore in `InfoDialog.refresh` and loader style preparation.
- **Depends on:** None
- **Acceptance:** No remaining `setOverrideCursor` outside `utils/generic.py`; tests cover set, restore, restore-on-exception.
- **Evidence:** `pytest tests/utils/test_generic.py tests/widgets tests/simulation -q --tb=short` passes; `grep -rn setOverrideCursor rana_qgis_plugin --include=*.py` (excluding legacy) shows only generic.py.

### Core Implementation

#### Task 2: Projects dialog and schematisation browser [P]
- **Model:** haiku 5.5 (single-call wraps)
- **Estimate:** ~15 lines
- **Parallel:** Tasks 2-6
- **Files:** `widgets/projects_selection_dialog.py` (`get_tenant_projects`), `widgets/schematisation_browser.py` (`fetch_schematisation_revisions`)
- **Description:** Wrap only the fetch calls (design sites 1, 4).
- **Depends on:** Task 1
- **Acceptance:** Wait cursor during the fetch; existing except branches unchanged.
- **Evidence:** existing widget tests pass.

#### Task 3: Rana item restore_session and login [SKIPPED]
- **Model:** haiku 5.5 (pitfall: in `login`, wrap only network fetches; never the provider-selection dialog)
- **Estimate:** ~20 lines
- **Files:** `data_items/rana_item.py`, possibly `auth.py`
- **Description:** Wrap `get_user_info`/`get_user_tenants` in `restore_session`; in `login`, wrap only the network fetches, not the provider-selection dialog (sites 2, 3).
- **Depends on:** Task 1
- **Acceptance:** Skipped because the authentication request can open a browser, so a busy cursor would incorrectly remain active during user interaction.
- **Evidence:** Design review confirmed this task should not be implemented.

#### Task 4: Schematisation wizard [P]
- **Model:** haiku 5.5 (pitfall: keep `processEvents`; enter the cursor before it so it repaints)
- **Estimate:** ~15 lines
- **Files:** `widgets/schematisation_new_wizard.py`
- **Description:** Wrap `create_rana_schematisation` and `fetch_schematisation` on finish (site 5); keep `processEvents`.
- **Depends on:** Task 1
- **Acceptance:** Cursor busy during creation, restored on error.
- **Evidence:** wizard tests pass; manual wizard finish.

#### Task 5: Processes panel cancel-job [P]
- **Model:** haiku 5.5
- **Estimate:** ~8 lines
- **Files:** `widgets/processes_panel.py`
- **Description:** Wrap `create_simulation_action` (site 6), keeping the existing button disable.
- **Depends on:** Task 1
- **Acceptance:** Cursor busy while cancelling.
- **Evidence:** processes panel tests pass.

#### Task 6: File item folder/file operations [P]
- **Model:** sonnet 5.5 (multi-step ops with existence checks and confirmation dialogs)
- **Estimate:** ~40 lines
- **Files:** `data_items/file_items.py`
- **Description:** Wrap `delete_folder`, `create_folder`, `rename_item` (both sites), `delete_file` (sites 7-10), excluding confirm/name-input dialogs.
- **Depends on:** Task 1
- **Acceptance:** Cursor only active during Loader calls; restored on exceptions.
- **Evidence:** `pytest tests/data_items -q --tb=short` passes.

### Integration & Polish

#### Task 7: Final check and manual test list
- **Model:** haiku 5.5
- **Estimate:** ~0 lines
- **Files:** none
- **Description:** Run unit tests and pre-commit; confirm manual UI paths from design.
- **Depends on:** Tasks 2-6
- **Acceptance:** All tests and hooks pass.
- **Evidence:** `pytest -q --tb=short` and pre-commit succeed.

## Notes
- Issue line numbers may have drifted; locate by function name.
- E2E tests not run locally.

## Progress
- [x] Task 1
- [x] Task 2
- [x] Task 3 (skipped: OAuth flow opens a browser)
- [x] Task 4
- [x] Task 5
- [x] Task 6
- [x] Task 7
