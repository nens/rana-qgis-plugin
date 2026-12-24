---
type: decision
id: 20261224-1020-no-publication-polling
date: 2026-12-24
status: accepted
supersedes: null
superseded_by: null
impacts: []
tags: [publications, refresh, polling]
participants: [engineer, build agent]
---

# No background polling for publication freshness

Date: 2026-12-24
Issue: nens/rana-qgis-plugin#578
Builds on: 20261224-1000-publication-auto-refresh-scope-opened-only.md,
20261224-1010-publication-update-marker.md

## Context
Considered adding a `QTimer`-based poller (modeled on the Processes panel's
10s job poller, `widgets/processes_panel.py`) to refresh `latest_version` for
open publications without waiting for focus-regain, so the "has update"
marker and refresh-action enablement stay current during long sessions.

## Decision
No new polling. Focus-regain already fetches `latest_version` for every
publication on each `RanaPublicationsDataItem.createChildren()` call. Once
decisions `20261224-1000` and `20261224-1010` are in place, that same fetch
already:
- freely rebuilds any publication with no opened layers, and
- drives the "has update" marker on anything stale-but-opened.

A poller would only add freshness for sessions that never regain OS focus,
a narrower case not worth the extra background requests and timer lifecycle
management.

## Consequences
- Marker/enablement staleness is bounded by "time since last focus-regain",
  not real time. Acceptable; revisit only if this proves annoying in practice.
