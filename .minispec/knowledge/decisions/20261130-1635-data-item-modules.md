---
type: decision
id: 20261130-1635-data-item-modules
date: 2026-11-30
status: accepted
supersedes: null
superseded_by: null
impacts:
  - rana_qgis_plugin/data_items/file_items.py
  - rana_qgis_plugin/data_items/folder_item.py
  - rana_qgis_plugin/data_items/file_item.py
  - rana_qgis_plugin/data_items/layer_item.py
  - rana_qgis_plugin/data_items/publication_items.py
  - rana_qgis_plugin/data_items/project_item.py
  - rana_qgis_plugin/data_items/gui_provider.py
  - tests/data_items/
  - e2e/
  - doc/
tags: [browser, data-items, structure, naming]
participants: [engineer, implementation-agent]
---

# One module per item family: file_items.py and publication_items.py

## Context

File-side browser items live in one module per class (`folder_item.py`,
`file_item.py`, `layer_item.py`, `table_item.py`), with a function-local import in
`RanaLayerDataItem.handleDoubleClick` to avoid a circular import. Publications add
five small, tightly coupled classes. With the publication layer item introduced,
"layer" alone becomes ambiguous (`20261130-1550-publication-item-classes`).

## Decision

- Group items per family in one module each:
  - `data_items/file_items.py`: `RanaFileFolderDataItem` (was `RanaFolderDataItem`),
    `RanaFilesDataItem`, `RanaFileDataItem`, `RanaFileLayerDataItem` (was
    `RanaLayerDataItem`); renames give symmetry with the publication items
  - `data_items/publication_items.py`: `RanaPublicationsDataItem`,
    `RanaPublicationDataItem`, `RanaPublicationFolderDataItem` (maps and folders),
    `RanaPublicationLayerDataItem`
- `table_item.py` / `RanaTableDataItem` stay as they are: the table item remains its
  own special item.
- `file_actions.py` stays separate (shared by both families).
- The move + renames are a separate, behaviour-neutral first commit on the branch
  ("Move file data items into file_items module") so review can skip it quickly.

## Consequences

- Removes `folder_item.py`, `file_item.py`, `layer_item.py`.
- The circular-import workaround in the layer item disappears.
- Imports update in `project_item.py`, `gui_provider.py`, `table_item.py` (keeps its
  function-local import, now from `file_items`), unit tests and e2e tests; module and
  class references in `doc/` are updated in the same commit.
- `tests/data_items/test_folder_item.py` and `test_file_item.py` merge into
  `test_file_items.py`.
