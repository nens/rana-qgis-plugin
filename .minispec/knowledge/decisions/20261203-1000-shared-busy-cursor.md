---
type: decision
id: 20261203-1000-shared-busy-cursor
date: 2026-12-03
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/utils/generic.py
  - rana_qgis_plugin/simulation/rana_folder_picker.py
  - rana_qgis_plugin/widgets/info_dialog.py
  - rana_qgis_plugin/loader.py
tags: [ux, cursor, refactor]
participants: [engineer, implementation-agent]
---

# Shared busy_cursor() in utils/generic.py

## Context

`busy_cursor()` exists in `simulation/rana_folder_picker.py`; `InfoDialog.refresh` and
`loader.py` (style preparation) hand-roll the same set/restore override cursor. Several
API calls that block the UI show no feedback (issue #557).

## Options Considered

- **A: `utils/generic.py`** (chosen) - existing module, no new file.
- **B: new `utils/ui.py`** - cleaner home, but an extra file for one function.
- **C: `utils/qgis.py`** - unrelated to its purpose.

## Decision

Move `busy_cursor()` unchanged (context manager, WaitCursor, restore in `finally`) to
`utils/generic.py`. Replace the three existing copies and apply it at the call sites in #557.

## Consequences

- One implementation; cursor always restored on exceptions.
- Nested use is safe: Qt's override cursor is a stack.
- Wizard `processEvents` stays; cursor does not replace it.
