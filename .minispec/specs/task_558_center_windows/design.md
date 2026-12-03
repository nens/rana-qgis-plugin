---
feature: task_558_center_windows
status: implemented
created: 2026-12-03
decisions: [20261203-1500-dialog-parent-centering]
---

# Center dialogs on the QGIS main window (#558)

## Overview
Dialogs started from file and publication items open over the datasource panel (left) because the panel widget is passed as parent. Make centering on the QGIS main window the default by removing `parent` from the loader API; only create folder, rename and delete keep the panel parent.
See ../../knowledge/decisions/20261203-1500-dialog-parent-centering.md.

## User Stories
- As a user, I want dialogs and wizards from file actions to appear centered on QGIS so I don't have to look at the far left of the screen.
- As a user, I want create/rename/delete prompts to appear near the datasource item I clicked.

## Components
### Loader (`loader.py`)
Remove `parent` parameter from: `point_user_to_processes`, `start_simulations`, `_start_simulations_from_wizard`, `import_schematisation_from_hcc`, `run_new_schematisation_wizard`, `upload_existing_schematisation`, `create_schematisation_from_scratch`, `start_simulation`, `create_model_for_revision`, `handle_simulation_request_for_latest_revision`, `start_simulation_tracker_process`, `save_revision`, `commit_opened_revision`, `commit_stored_revision`, `upload_files`. Inside, use `resolve_parent()` (or the communication helpers, which already do) for dialogs, wizards, `QFileDialog`, `QMessageBox`.

### Data items (`data_items/file_items.py`, `publication_items.py`)
- Stop passing `parent` to loader calls.
- History, revision history and info dialogs get `resolve_parent()`.
- `create_subfolder`, `rename_folder`, `rename_file`, `delete_folder`, `delete_file` keep `parent` (panel) unchanged.

### Other callers
- Processes dock / `ProcessesPanel`: unchanged. It calls none of the affected loader methods, and its own dialogs (e.g. `processes_panel.py` cancel prompt) keep their current parent.
- `layer_tree_menu.save_revision`: already passes the main window; just drop the argument.
- `version_history_dialog.create_model`: drops `self`; the dialog is modal, so `resolve_parent()` still resolves to it (active modal widget).

### File picker for "Upload existing"
`upload_existing_schematisation` calls `get_filepath(parent, ...)` in the loader itself, so it is covered by the loader change (use `resolve_parent()`). Dialogs launched by wizards keep their own parents.

## Interface
No new API. `communication.resolve_parent` is the single placement helper.

## Manual test paths (UI)
Per the table in #558, from a file/folder item: upload files, add schematisation (catalogue / existing incl. file picker / new), version history, file and publication info, start simulation (model-exists question + wizard), save local revision (all three dialogs) → all centered on QGIS main window. Create folder, rename, delete → still on the panel near the item.

## Open Questions
- None; verify during implementation that no remaining `QFileDialog`/`QMessageBox` in the loader or items still uses the panel parent.
