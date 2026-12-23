---
type: decision
id: 20261218-0830-missing-layer-id-no-fallback
date: 2026-12-18
status: superseded
supersedes: null
superseded_by: 20261223-1540-fail-unresolvable-publication-layer
impacts:
  - rana_qgis_plugin/workers/styling.py
  - rana_qgis_plugin/loader.py
tags: [styling, vector, error-handling]
participants: [margriet, ai]
---

# Missing layer id: require descriptor on open, no fallback at sync

## Context

With `20261218-0813-layer-id-from-descriptor-at-open`, style naming depends on
`rana/layer_id` on the layer. A layer could lack it when:

1. it was opened by pre-fix code and saved in a project (dev/test only, the
   native-datasource branch is unreleased);
2. the descriptor fetch fails on open while the file download succeeds;
3. no descriptor layer matches the name (stale `layer_in_file` after reprocessing)
   — but then `layername=<stale>` cannot be opened either, so the layer never exists.

## Options Considered

### Option 1: Require the descriptor on open; no fallback at sync

Descriptor fetch failure fails the open (case 2 cannot occur). Only case 1
remains; a missing id makes the builder find no layer and the existing
"Layer not found for …" error is shown.

- ✅ No fallback code; never uploads a wrongly named QML
- ❌ Dev projects from before the fix need their layers reopened

### Option 2: Open without id, block only style sync

- ✅ Layer still usable on a descriptor failure
- ❌ Extra state/path to handle for an unlikely failure

### Option 3: Fall back to the OGR layername from the source URI

- ✅ Works when id == name
- ❌ Silently wrong when sanitisation changes the name (the bug being fixed)

## Decision

We chose **Option 1**: it removes case 2 by construction and leaves only a
dev-only case, which the existing validation error already covers.

## Consequences

### Positive

- ✅ No fallback branches in builders

### Negative

- ⚠️ Opening a vector file/publication layer now fails if the descriptor cannot be fetched
- ⚠️ Pre-fix dev projects: reopen layers to sync styles

## Code References

- `prepare_style_item` / `validate_layers`: `rana_qgis_plugin/workers/styling.py`

## Related Decisions

- `20261218-0813-layer-id-from-descriptor-at-open`
