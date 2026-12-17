---
type: decision
id: 20261214-0925-publication-opened-version-is-group-stamp
date: 2026-12-14
status: superseded
supersedes: null
superseded_by: 20261217-1000-publication-opened-version-is-layer-stamp
impacts:
  - rana_qgis_plugin/layer_management/layer_manager.py
  - rana_qgis_plugin/loader.py
tags: [publications, versions, styling, sync]
participants: [engineer, implementation-agent]
---

# The publication group's version stamp is the single opened (base) version

## Context

Syncing a publication style creates a new publication version, built from a base
version with the new `style_id`s filled in. "Overwrite" (decision on conflicts) means:
publish the opened version plus our styles, without matching anything into a newer
version. That needs one opened version per publication. Today
`rana/publication_version` is stamped on the publication group only and is
overwritten on every open (feat_565), so layers of one publication may come from
different versions.

## Options Considered

### Option A: One version per publication, enforced on open
- ✅ One base per publication; consistent after sync
- ❌ Requires an open-time check/prompt whose UX is not decided yet

### Option B: Version per layer
- ❌ No clear base when versions are mixed; more state to update after sync

### Option C: Keep the group stamp as is
- ✅ No change
- ❌ Mixed versions possible

## Decision

**For this feature, assume one version is opened per publication: the publication
group's `rana/publication_version` is the base version.** What happens when a layer is
opened from a different version than the group (prompt, refuse, reload) is being
decided with UX and PO and is out of scope here; the open flow stays as in feat_565.

The sync code reads the base version from one place (a helper on the publication
group), so the open-time rule can be added later without touching the sync flow.

## Consequences

- Known gap: if layers were opened from different versions, a sync publishes the group
  version's structure with the new style ids; layers opened from an older version may
  get styles attached to nodes of the group version. Matching is by node path keys, so
  a node that does not exist in the base version is reported as not synced.
- After a successful sync, only the group stamp has to be updated.
