---
type: decision
id: 20261202-1000-generic-info-dialog
date: 2026-12-02
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/widgets/info_dialog.py
  - rana_qgis_plugin/widgets/file_info_dialog.py
  - rana_qgis_plugin/widgets/publication_info_dialog.py
tags: [dialogs, publications, refactor]
participants: [engineer, implementation-agent]
---

# Extract a generic InfoDialog base class

## Context

The publication info dialog needs the same shell as `FileInfoDialog`: scroll area of
collapsible boxes, Refresh button, error label, fit-to-content sizing, modal `exec()`.

## Options Considered

- **A: Base `InfoDialog`, `FileInfoDialog` and `PublicationInfoDialog` subclass it** (chosen)
  - ✅ Removes ~100 lines of duplication; matches existing `SchematisationFileInfoDialog` subclassing
  - ❌ Touches working code (mitigated: behaviour-neutral first commit)
- **B: Separate dialog, copy the shell**
  - ✅ No regression risk
  - ❌ Duplication

## Decision

**Option A**, in `widgets/info_dialog.py`. The base owns the shell, `show_error`,
`_fit_to_content`, `showEvent` and the `refresh()` skeleton (disable button, `fetch()`,
`populate(model)`, re-enable, refit). Subclasses implement `setup_boxes()`, `fetch()` and
`populate()`. "Same modal" means both open via `exec()`.

## Consequences

- File dialog tests must keep passing unchanged.
