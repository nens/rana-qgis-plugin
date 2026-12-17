---
type: decision
id: 20261217-1000-publication-opened-version-is-layer-stamp
date: 2026-12-17
status: accepted
supersedes: 20261214-0925-publication-opened-version-is-group-stamp
superseded_by: null
impacts:
  - rana_qgis_plugin/layer_management/layer_manager.py
  - rana_qgis_plugin/layer_management/layer_tree_menu.py
  - rana_qgis_plugin/layer_management/close_sync_prompt.py
  - rana_qgis_plugin/loader.py
tags: [publications, versions, styling, sync]
participants: [engineer, implementation-agent]
---

# The per-layer version stamp is the source of the opened version

## Context

Syncing a publication style creates a new publication version, built from the opened
version with the new `style_id`s filled in. Decision `20261214-0925` made the publication
group's `rana/publication_version` the single stored opened version. The implementation
does it differently: every publication layer is stamped on open
(`stamp_publication_version`), the sync reads the version per layer
(`opened_publication_version(layer)`), and after a sync `set_opened_publication_version`
stamps all layers of the publication and its root groups. The base version for a
publication sync comes from the first dirty item's version.

## Options Considered

### Option A: Group stamp is the source (decision 0925)
- ✅ One value per publication
- ❌ Does not match how layers are opened and captured; the sync needs the layer's
  version at capture time anyway

### Option B: Per-layer stamp is the source, group stamps kept in sync
- ✅ Matches the code; the version travels with each captured `PublicationStyleTarget`
- ✅ Group stamps stay useful for the Browser and for a future open-time check
- ❌ Layers of one publication can carry different versions; no check for this yet

## Decision

We chose **Option B** because the sync already works per layer and the item captures
its own version. The opened version is read from the layer's `rana/publication_version`
stamp. Group stamps (publication group and root groups) are written on open and after a
sync so they match the layers, but the sync does not read them for the base version.

## Consequences

### Positive

- ✅ No extra lookup from layer to group at capture time
- ✅ After a sync, layers and groups show the same version without a separate source of truth

### Negative

- ⚠️ Known gap: if a publication's dirty layers carry different versions, the first
  item's version is used as the base for the publication sync. There is no warning yet.
- ⚠️ Layers opened from an older version may get styles attached to nodes of the base
  version. Matching is by node path keys; a node missing in the base is reported as not
  synced.

### Neutral

- A future ticket on refreshing opened publications will handle mixed versions (prompt,
  refuse or reload); this decision does not decide that.

## Code References

- Stamp on open and after sync: `rana_qgis_plugin/layer_management/layer_manager.py:stamp_publication_version()`, `set_opened_publication_version()`
- Read per layer at capture: `rana_qgis_plugin/layer_management/layer_manager.py:opened_publication_version()`, used in `layer_tree_menu.py` `capture_publication_style_items`
- Base version for the publication sync: `rana_qgis_plugin/loader.py:Loader.build_publication_style_task()`

## Related Decisions

- `20261214-0925-publication-opened-version-is-group-stamp` (superseded by this one)
- `20261214-0940-publication-style-sync-conflicts`
- `20261214-0955-publication-style-sync-post-state`

## Notes

Supersedes `20261214-0925`. Feature: feat_566_sync_styling.
