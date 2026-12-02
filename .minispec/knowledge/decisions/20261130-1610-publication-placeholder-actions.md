---
type: decision
id: 20261130-1610-publication-placeholder-actions
date: 2026-11-30
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
  - rana_qgis_plugin/data_items/file_actions.py
tags: [browser, publications, context-menu, ux]
participants: [engineer, implementation-agent]
---

# Unwired publication actions are enabled and show a message-bar notice

## Context

The ticket lists several context actions as "not wired": publication info, open all
maps (publication), open all (map, folder), open (layer). `data_items/` has no existing
pattern for placeholder actions; history-dialog placeholder buttons
(`20260928-1752-revision-action-stubs`) were visible and inert.

## Options Considered

### Option A: Visible but disabled
- ✅ Honest; wiring later = enable + connect
- ❌ Greyed entries look unfinished

### Option B: Visible, enabled, show "not available yet" notice (chosen)
- ✅ User gets explicit feedback instead of a silent no-op
- ❌ A clickable action that does nothing substantive

### Option C: Omit until wired
- ❌ Ticket explicitly lists them

## Decision

**Option B.** Placeholder actions are enabled; triggering them calls
`self.loader.communication.bar_info("<action> is not available yet")` (QGIS message
bar, auto-dismiss). `UICommunication` is reachable from every item via `loader`, as in
`file_item.py`.

New action labels are added to the existing `FileAction` enum (reusing `OPEN_IN_QGIS`,
`OPEN_IN_BROWSER`, `REFRESH`), because `gui_provider.py` multi-select gating matches
actions by enum text; a second enum would split that source of truth. New members:
"Create publication", "Publication info". "Open all maps" and "Open all" were
later merged into `OPEN_IN_QGIS` ("Open").

## Consequences

- Wiring an action later replaces the notice handler; menu layout does not change.
- `FileAction` now covers more than files; a rename (e.g. `BrowserAction`) can be
  considered separately.
