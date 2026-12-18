---
type: decision
id: 20261218-0910-auto-add-global-setting
date: 2026-12-18
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/widgets/settings_dialog.py
  - rana_qgis_plugin/widgets/projects_selection_dialog.py
  - rana_qgis_plugin/utils/settings.py
tags: [settings, ux]
participants: [margriet, ai]
---

# Auto-add is a global boolean setting, default on

## Context

Clients differ on whether new projects should be shown automatically. Per-tenant
vs global, and a first-run prompt, were discussed.

## Decision

- **Global** `QgsSettings` boolean `rana/auto_add_projects`, **default True**.
- **No first-run prompt.** A prompt was never in the specs; it also raised
  threading questions (`createChildren()` runs on a background thread) and
  startup-modal concerns. Dropped entirely.
- Checkbox "Show new projects automatically" in `RanaSettingsDialog`, with help
  text that it only affects projects first seen afterwards.
- The same checkbox in `ProjectsSelectionDialog`, saved on OK only.
- Stamping (see 20261218-0900) uses the setting's value at first sight.
