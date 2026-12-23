---
type: decision
id: 20261223-1530-qml-naming-and-publication-fallback
date: 2026-12-23
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/workers/styling.py
  - rana_qgis_plugin/workers/download.py
  - rana_qgis_plugin/layer_management/layer_manager.py
  - rana_qgis_plugin/utils/qgis.py
tags: [styling, qml, publications, compatibility]
participants: [margriet, agent]
---

# Escape QML names symmetrically and fall back to layer_in_file for publications

## Context

The Rana layer name (gpkg layer name) is not guaranteed to be a safe file name.
`get_qml_name_for_layer` (`quote(name, safe='')`, added in #382) produces a
safe, reversible (collision-free) file name, but was only applied when opening:
uploads write `{layer.name()}.qml` unescaped, so styles of layers with special
characters already fail to load.

The backend stores `qml.zip` as-is and only exposes the style JSON to the
frontend; QML files are produced and consumed only by the plugin, so their
naming is ours to choose.

Styles already on the server:

| Existing QML | Name in zip | Recoverable |
|---|---|---|
| File layer, plain name, not renamed | `pipes.qml` | yes, escaped name is identical |
| File layer with special characters | `my layer.qml` | already broken today; not recovered |
| File layer renamed in panel before upload | `<old display name>.qml` | no; also broken in the FE, accepted |
| Publication layer | `{layer_in_file}.qml` | yes, via fallback |

Publication styles have been uploaded for about a year, so the publication case
must keep working.

## Options Considered

### Fallback order 1 → plain name → layer_in_file

- ❌ The plain-name fallback only recovers styles that already fail to load today

### Fallback order 1 → layer_in_file (publications only)

- ✅ Keeps all publication styles uploaded so far
- ✅ Minimal migration code

## Decision

- Upload: zip entry is `get_qml_name_for_layer(rana_name)`.
- Open (all vector layers): look up `get_qml_name_for_layer(rana_name)`.
- Open (publications only): fall back to `{layer_in_file}.qml`.

No fallback for unescaped names or panel-renamed file layers; users re-sync the
style once, after which only the new format applies.

## Consequences

### Positive

- ✅ Upload and open use one naming helper
- ✅ Layers with special characters get working styles
- ✅ Existing publication styles keep loading

### Negative

- ⚠️ File styles saved from panel-renamed layers or names with special characters stay lost until re-synced
- ⚠️ The `layer_in_file` fallback is migration code that should be removable once old styles are re-saved

## Code References

- `rana_qgis_plugin/utils/qgis.py:get_qml_name_for_layer()`
- `rana_qgis_plugin/workers/styling.py:VectorStyleBuilder.prepare()`
- `rana_qgis_plugin/workers/download.py:select_vector_qml()`, `PublicationFileDownloadContext.select_qml()`
- `rana_qgis_plugin/layer_management/layer_manager.py:open_vector_layer_from_file()`
