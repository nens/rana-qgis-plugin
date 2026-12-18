---
feature: auto-add-projects-option
branch: feat_569_auto_add_optional
status: implemented
created: 2026-12-18
decisions:
  - 20261218-0900-project-visibility-explicit-entries.md
  - 20261218-0910-auto-add-global-setting.md
---

# Optional auto-add of new projects (#569)

## Overview
Users choose whether newly appearing Rana projects are shown in the Browser
automatically. Global setting, default "on"; no first-run prompt. Visibility moves from a blocklist
to explicit per-project entries, stamped with the current default on first sight.

## User Stories
- As a user with many projects, I want new projects not to appear automatically.
- As a client who wants everything, I want auto-add to remain the default.

## Components
### utils/settings.py
- `auto_add_projects() -> bool` (default True) / `set_auto_add_projects(bool)`
- Store: `hidden_projects.json` replaced by per-scope `{project_id: visible}`
  (new file name, e.g. `project_visibility.json`); `get_project_visibility`,
  `set_project_visibility`, `stamp_new_projects(base_url, tenant_id, ids, default)`.
  `hide_project`/`unhide_project` write explicit entries.
### data_items/rana_item.py
`createChildren`: stamp unlisted ids with `auto_add_projects()`, then filter on entries.
### widgets/projects_selection_dialog.py
Reads/writes explicit entries; unlisted rows are shown per the current default. Also has the auto-add checkbox, saved on OK only.
### widgets/settings_dialog.py
Checkbox "Show new projects automatically" + help text.

## Out of scope
First-run prompt; migration of old file; per-tenant setting.

## Manual testing
Default on: new project appears; turn off -> new project absent, others kept;
settings toggle; Select projects dialog; Don't show this project; tenant switch.
