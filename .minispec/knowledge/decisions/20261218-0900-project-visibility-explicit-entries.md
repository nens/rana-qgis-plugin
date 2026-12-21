---
type: decision
id: 20261218-0900-project-visibility-explicit-entries
date: 2026-12-18
status: accepted
supersedes: 20260803-1000-project-visibility-blocklist
superseded_by: null
impacts:
  - rana_qgis_plugin/utils/settings.py
  - rana_qgis_plugin/data_items/rana_item.py
  - rana_qgis_plugin/widgets/projects_selection_dialog.py
tags: [projects, visibility, settings]
participants: [margriet, ai]
---

# Project visibility: explicit per-project entries, stamped on first sight

## Context

Issue #569: users want to not auto-add every new project; others want to keep it.
The blocklist cannot tell "seen and left visible" from "brand new".

## Options Considered

1. Allowlist mode next to the blocklist: two stores, conversion on mode switch.
2. Blocklist plus "known projects" snapshot: subtle upkeep.
3. One store with an explicit visible/hidden entry per project.

For option 3, unlisted projects either follow the live default (flipping the
setting mass-hides projects the user has been using) or are stamped on first
sight with the default current at that time.

## Decision

Option 3 with stamping. Per `(base_url, tenant_id)` the store maps
project id -> bool (visible). On each project fetch, projects without an entry
get one equal to the global auto-add setting. The selection dialog and
"Don't show this project" overwrite entries. Flipping the setting only affects
projects first seen afterwards. No migration of the old format (unreleased).

## Consequences

- ✅ Changing the setting never changes what the user currently sees.
- ⚠️ The fetch path writes (only when new projects appear).
- ⚠️ Stamping must not run before the setting is chosen.

## Related Decisions

- ../../knowledge/decisions/20260803-1000-project-visibility-blocklist.md
