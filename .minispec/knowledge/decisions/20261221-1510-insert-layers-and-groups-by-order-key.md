---
type: decision
id: 20261221-1510-insert-layers-and-groups-by-order-key
date: 2026-12-21
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/layer_management/layer_manager.py
tags: [layer-ordering, layer-tree]
participants: [engineer, build agent]
---

# Replace append-only layer/group placement with insertion by order key

## Context

`add_layer_to_group` (`layer_manager.py:469-492`) always appends a new
layer at `len(group.children())`, except for a special case: a layer with
the same name and source as an existing one is removed and reinserted at
its old index. `add_group_in_canonical_order` (`layer_manager.py:188-213`)
already does comparator-based insertion, but only for the two well-known
top-level segments (`files`, `publications`); groups below that level are
still appended via plain `addGroup`.

With each layer and group now carrying an order key
(20261221-1500-layer-order-key-derived-from-intrinsic-data), placement can
compare keys instead of always appending. Three sub-decisions were needed:

1. Whether to extend ordered insertion to groups below the top level, since
   opening a whole folder with both files and subfolders puts them as
   siblings in the same group.
2. Whether layers with no key (user-added layers, or layers from before
   this change) should be disturbed by the new comparator.
3. Whether a *replaced* layer (same name/source as an existing one) should
   re-insert by its current key, or keep today's "stay at the old index"
   behavior.

## Options Considered

### Option 1: Layers only, groups unchanged

Add key-based insertion to `add_layer_to_group` only; leave subgroup
creation appending as today.

- ✅ Smallest diff.
- ❌ Opening a folder with both subfolders and files directly in it (a
  common "open whole folder" action) still produces an unpredictable
  mixed order between subgroups and files, which is exactly the bug being
  fixed, just one level up.

### Option 2: Layers and groups, by the same comparator

Extend the same "insert before the first keyed sibling with a greater key"
logic to subgroup creation (folders within folders), reusing the
`0:`/`1:` + lowercased-name convention already used for file/folder keys.

- ✅ Closes the mixed-sibling gap with one more call site of the same
  comparator, not a second mechanism.
- ✅ Matches user expectation: "the panel should match the browser" applies
  to the whole tree, not just leaf groups.
- ❌ Slightly larger diff than Option 1.

### Replacement behavior: reinsert by key vs. keep old index

A layer is only "replaced" (same name + source) when re-opening something
already present. A rename changes the name, so it is not recognized as the
same layer and is simply inserted fresh by key — this case needs no special
handling. A replaced layer's key never changes: file keys are names, and
publications are always opened from one version with fixed content (a
future ticket prevents mixing versions).

- **Reinsert by key**: one insertion code path for both new and replaced
  layers; the result equals the old position anyway.
- **Keep old index**: matches today's exact behavior for the replace case;
  requires two separate code paths (new vs. replaced).

## Decision

We chose **Option 2 (extend ordered insertion to groups)** and
**reinsert-by-key for replacements**.

Both choices converge on a single mechanism: one comparator, used
everywhere a Rana-tagged child (layer or group) is placed among its
siblings, with no special-cased index-preservation path.

## Consequences

### Positive

- ✅ One insertion function instead of two parallel code paths
  (new-add vs. replace).
- ✅ Mixed folder/subfolder siblings order correctly, not just flat lists
  of files or publication layers.
- ✅ `add_group_in_canonical_order` and `_CANONICAL_GROUP_ORDER` can be
  removed: `files`/`publications` ordering is expressed as their keys
  `(0, "files")`/`(1, "publications")`.

### Negative

- ⚠️ Slightly more surface area changed than the minimal "fix layer
  ordering only" option, since subgroup creation is also touched.

### Neutral

- Unkeyed siblings (user-added layers, or layers predating this change)
  are skipped when scanning for the insert position and are never moved by
  it; they act as fixed points the new comparator works around.
- Publication-embedded indices (`"{index}:{name}"`) are parsed into
  `(int, name.lower())` before comparison, not compared as raw strings.
  This avoids the lexicographic bug where `"10:x"` sorts before `"2:x"` as
  text. The browser compares its sort keys as strings, so the publication
  items' sort keys are zero-padded (`publication_sort_key`); the Browser and
  the panel then both follow the publication's order.

## Code References

- Current append/replace logic to change: `layer_manager.py:469-492`
  (`add_layer_to_group`)
- Comparator-based insertion for `files`/`publications` only, to be
  replaced: `layer_manager.py:185-213` (`_CANONICAL_GROUP_ORDER`,
  `add_group_in_canonical_order`)
- Group lookup/creation to extend: `layer_manager.py:216-280`
  (`find_or_create_group`)

## Related Decisions

- 20261221-1500-layer-order-key-derived-from-intrinsic-data

## Notes

`add_layer_to_qgs_project` (root-level, simulation-wizard-only) is not
touched by this decision; see the companion decision's notes.
