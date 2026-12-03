---
feature: task_558_center_windows
status: planned
created: 2026-12-03
chunk_size: adaptive
total_tasks: 3
estimated_lines: 250
---

# Center dialogs on QGIS main window (#558) Tasks

## Overview
Implements ../design.md: remove `parent` from `Loader` workflow methods so dialogs center on the main window; create/rename/delete keep the panel parent. Work is mostly mechanical but the loader methods call each other, so tasks follow call chains rather than files. Each task leaves the suite green and is committable on its own.

## Task List

#### Task 1: Schematisation and upload chain
- **Estimate:** ~100 lines (mostly deletions + test updates)
- **Files:** `loader.py`, `data_items/file_items.py`, `tests/loader/test_schematisation.py`, `tests/loader/test_upload.py`, `tests/data_items/test_file_items.py`
- **Description:** Drop `parent` from `upload_files`, `import_schematisation_from_hcc`, `run_new_schematisation_wizard`, `upload_existing_schematisation` (incl. `get_filepath`), `create_schematisation_from_scratch`. Use `resolve_parent()` inside. Update the item lambdas.
- **Depends on:** None
- **Acceptance:** Upload files, add schematisation (3 routes) have no `parent` argument; "Upload existing" file picker centered.
- **Evidence:** `pytest` passes; `grep -n "parent" ` on these methods shows no panel parent.

#### Task 2: Simulation and revision chain
- **Estimate:** ~120 lines
- **Files:** `loader.py`, `data_items/file_items.py`, `widgets/version_history_dialog.py`, `layer_management/layer_tree_menu.py`, `tests/loader/test_simulation.py`, related tests
- **Description:** Drop `parent` from `point_user_to_processes`, `start_simulations`, `_start_simulations_from_wizard`, `start_simulation`, `create_model_for_revision`, `handle_simulation_request_for_latest_revision`, `start_simulation_tracker_process`, `save_revision`, `commit_opened_revision`, `commit_stored_revision`. Update the three external callers. Processes dock untouched.
- **Depends on:** Task 1 (avoids merge conflicts in `file_items.py`/`loader.py`; not a logical dependency)
- **Acceptance:** Model-exists question, simulation wizard, and all three save-revision dialogs go through `resolve_parent()`.
- **Evidence:** `pytest` passes; no remaining `parent` in these signatures.

#### Task 3: Item-owned dialogs and audit
- **Estimate:** ~30 lines
- **Files:** `data_items/file_items.py`, `data_items/publication_items.py`, tests
- **Description:** History, revision history, file/publication info dialogs get `resolve_parent()`. Confirm create/rename/delete (and their error dialogs) still use panel `parent`. Grep remaining `QFileDialog`/`QMessageBox` in loader and items for stray panel parents. Add a unit test that history/info dialogs are constructed with the resolved parent and that rename/create/delete use the panel parent.
- **Depends on:** Task 1, 2
- **Acceptance:** Only the five create/rename/delete methods use the panel parent.
- **Evidence:** `pytest` and pre-commit pass; manual check of the #558 table (see design "Manual test paths").

## Notes
- No new files. Per AGENTS.md: commit only files touched; E2E not run locally.
- Suggested model: Sonnet for all tasks (see conversation); Haiku only for a mechanical test-fixup pass if desired.

## Progress
- [x] Task 1: Schematisation and upload chain
- [ ] Task 2: Simulation and revision chain
- [ ] Task 3: Item-owned dialogs and audit
