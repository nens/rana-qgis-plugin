---
feature: feat_557_busy_cursor
status: planned
created: 2026-12-03
decisions:
  - 20261203-1000-shared-busy-cursor
---

# Busy Cursors for Blocking API Calls Design

Issue: https://github.com/nens/rana-qgis-plugin/issues/557

## Overview

Move `busy_cursor()` to `rana_qgis_plugin/utils/generic.py` and wrap the synchronous
API calls where the UI currently blocks without feedback.

## User Stories

- As a user, I want a wait cursor while the plugin waits on the API so I know it is not frozen.

## Components

### `busy_cursor()` (utils/generic.py)
`@contextmanager`; `QApplication.setOverrideCursor(WaitCursor)`, `restoreOverrideCursor()` in `finally`.

### Existing copies replaced
- `simulation/rana_folder_picker.py`: delete local definition, import shared one.
- `widgets/info_dialog.py` `refresh`: use `with busy_cursor(): model = self.fetch()`.
- `loader.py` (~2023, style preparation): replace inline set/restore.

### New call sites (wrap only the blocking call)
| # | Location | Call |
|---|---|---|
| 1 | widgets/projects_selection_dialog.py `fetch_and_populate` | `get_tenant_projects` |
| 2 | data_items/rana_item.py `restore_session` | `get_user_info`, `get_user_tenants` |
| 3 | data_items/rana_item.py `login` | auth fetch |
| 4 | widgets/schematisation_browser.py ~192 | `fetch_schematisation_revisions` |
| 5 | widgets/schematisation_new_wizard.py ~108-112 | `create_rana_schematisation`, `fetch_schematisation` |
| 6 | widgets/processes_panel.py ~826 | `create_simulation_action` |
| 7 | data_items/file_items.py ~227 | `Loader.delete_folder` |
| 8 | data_items/file_items.py ~241 | `Loader.create_folder` |
| 9 | data_items/file_items.py ~256, ~545 | `Loader.rename_item` |
| 10 | data_items/file_items.py ~530 | `Loader.delete_file` |

Rules: wrap only the network call, never a modal dialog/prompt (cursor must not be busy
while the user is asked to confirm); wizard keeps existing `processEvents`.

## Data Model
None.

## Testing
- Unit test in `tests/utils/test_generic.py`: cursor set inside the block, restored after, and restored when the body raises (check `QApplication.overrideCursor()`).
- Manual UI paths: open projects dialog + change filter; expand Rana tree first time (restore session); login via tree action/double-click; select schematisation row in browser; finish new-schematisation wizard; cancel a job in Processes panel; create/rename/delete folder and rename/delete file in tree; open file/publication info dialog refresh; upload styles.

## Out of scope
Moving calls to background threads; changing progress bars.

## Open Questions
- Line numbers in the issue may have drifted; locate by function name.
