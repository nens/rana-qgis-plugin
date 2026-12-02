---
type: decision
id: 20261202-1010-publication-info-content
date: 2026-12-02
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/widgets/publication_info_dialog.py
  - rana_qgis_plugin/widgets/publication_info_models.py
  - rana_qgis_plugin/widgets/info_models.py
tags: [publications, dialogs, api]
participants: [engineer, implementation-agent]
---

# Publication info dialog content and data sources

## Decisions

- **Version**: always the latest version (matches the Browser items). No version (404):
  maps box shows "No published version"; General still loads.
- **Fetches per refresh**: `get_publication_details`, `get_publication_version_details(latest=True)`,
  `get_publication_version_files` (files only supply each layer's data type).
- **No per-layer descriptor calls**; no open/save-style logic. Layer with missing file:
  warning icon + "File not found".
- **Thumbnail skipped.** API has only `GET .../publications/{id}/thumbnail` (auth, JPEG,
  204 presumably = none); no URL/flag in any response. Revisit as a follow-up.
- **General box** (from legacy): name + created, markdown description (mistune,
  auto-linked URLs), creator avatar + name + `updated_at`. Own `PublicationGeneralWidget`.
- **Maps box**: read-only tree, Name + Type columns only; maps bold, folders folder icon,
  layers type icon; all expanded.
- **Model**: `PublicationInfoModel` in the style of `FileInfoModel`, reusing the shared
  `widgets/info_models.py` (`FieldValue`, `parse_timestamp`, `parse_username`). Map tree built separately from the Browser's
  `build_layer_items` to avoid coupling dialog and data items.
- **Code reuse from legacy**: copy (not import) the description rendering and the
  sectioned general layout; legacy may be left as is.
