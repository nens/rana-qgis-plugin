---
type: decision
id: 20261204-1050-publication-open-eligibility
date: 2026-12-04
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/publication_items.py
  - rana_qgis_plugin/loader.py
tags: [publications, open, extensibility]
participants: [engineer, implementation-agent]
---

# Publication open eligibility: legacy parity behind one extension point

## Context

Legacy (`PublicationLayerManager.add_from_file`, `layer_manager.py:302`) opens:
vector with `layer_in_file` (only that sub-layer), raster, and scenario with
`layer_in_file` (as a WMS layer, no download). Schematisations are never openable;
vectors without `layer_in_file` and other types are silently skipped. Legacy decided
eligibility via `get_file_actions_by_data_type` plus special cases. Schematisations
must remain addable later (via the schematisation editor, as for files).

## Options Considered

### Option A: Legacy parity
- ✅ Known behaviour; minimal
### Option B: Parity + vector without `layer_in_file` opens all layers
- ✅ More openable
- ❌ Beyond legacy; unclear whether the backend produces such nodes

## Decision

**Option A**, decided by a single function
`publication_open_kind(layer, file) -> PublicationOpenKind | None` with members
`VECTOR_LAYER`, `RASTER`, `SCENARIO_WMS`; `None` for everything else (including
`threedi_schematisation`).

Presentation:
- Layer with file: "Open" always listed; disabled with tooltip
  ("Opening <data type> from a publication is not supported") when kind is `None`;
  double-click does nothing then.
- Layer without file: no "Open" (unchanged, `20261130-1540-publication-layer-kinds`).
- Map / folder / publication: "Open" enabled when any descendant is openable;
  bulk open skips non-openable descendants and reports the skipped count.

## Consequences

- Adding schematisations later = new enum member + branch + handler delegating to the
  schematisation editor path; item classes are untouched.
- Style sync applies to `VECTOR_LAYER` and `RASTER` only (not `SCENARIO_WMS`).

## Updates

- 2026-12-08: double-clicking a layer that cannot be opened shows the same message as a
  warning ("file not found" for a missing file) and opens nothing. The click still
  counts as handled. The Open action stays disabled with its tooltip.
