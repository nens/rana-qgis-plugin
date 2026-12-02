---
feature: feat_550_publication_details
status: planned
created: 2026-12-02
chunk_size: adaptive
total_tasks: 11
estimated_lines: 600
---

# Publication Info Dialog Tasks

## Overview
Implements the design in `design.md`: generic `InfoDialog` base, publication model,
publication widgets, publication dialog and wiring of the "Publication info" context action.

## Task List

### Foundation

#### Task 1: Extract generic `InfoDialog` (behaviour-neutral)
- **Model:** Sonnet 5.5
- **Estimate:** ~150 lines (mostly moved code, incl. tests)
- **Files:** `rana_qgis_plugin/widgets/info_dialog.py` (new), `rana_qgis_plugin/widgets/file_info_dialog.py`, `tests/widgets/test_info_dialog.py` (new), `tests/widgets/test_file_info_dialog.py` (new)
- **Description:** Move the shell into `InfoDialog` per the skeleton in `design.md` (`setup_boxes()`, `fetch()`, `populate()`, `refresh()` skeleton, `show_error`, `_fit_to_content`, `showEvent`). `FileInfoDialog`: `_fetch_descriptor` + model building -> `fetch()`, `_populate_widgets` -> `populate()`, attributes set before `super().__init__`. `SchematisationFileInfoDialog`: replace the `refresh()` override by a `fetch()` override (partial failures still `show_error` and continue). Update call sites in `file_items.py` only if the constructor signature changes.
- **Depends on:** None
- **Acceptance:** File and schematisation dialogs behave exactly as before.
- **Evidence:** Offscreen tests (API calls patched at the `api` boundary, no widget mocks): `test_info_dialog.py` with a stub subclass (refresh disables/re-enables button; fetch None -> populate not called; partial error shown while populate still runs); `test_file_info_dialog.py` (descriptor failure -> error label, Refresh enabled; success populates General; schematisation partial failure shows error and still populates). Manual check of both dialogs.

### Model

#### Task 1b: Extract shared `info_models` (behaviour-neutral)
- **Model:** Haiku 5.5
- **Estimate:** ~60 lines moved
- **Files:** `rana_qgis_plugin/widgets/info_models.py` (new), `rana_qgis_plugin/widgets/info_dialog.py` (`update_label`, `make_item` moved in), `rana_qgis_plugin/widgets/file_info_models.py`, `rana_qgis_plugin/widgets/file_info_dialog.py`, `rana_qgis_plugin/widgets/publication_info_models.py`, `tests/widgets/test_info_models.py` (new), `tests/widgets/test_file_info_models.py`
- **Description:** Move `FieldValue`, `parse_timestamp`, `parse_username` (renamed from `FileInfoModel.username`), `InfoRow`, `InfoSection` into `info_models.py`; move `update_label`, `make_item` into `info_dialog.py`. `file_info_models.py` and `publication_info_models.py` import from `info_models.py`; no re-exports.
- **Depends on:** Task 1, Task 2
- **Acceptance:** Behaviour unchanged; file and publication models import the shared names.
- **Evidence:** Existing tests pass (moved tests now in `test_info_models.py`).

#### Task 2: Publication general info [P]
- **Model:** Haiku 5.5
- **Estimate:** ~50 lines incl. tests
- **Files:** `rana_qgis_plugin/widgets/publication_info_models.py` (new), `tests/widgets/test_publication_info_models.py` (new)
- **Description:** `PublicationInfoModel` and `PublicationGeneralInfo`; `get_general_info()` using `FieldValue`, `parse_timestamp`, `parse_username` from `widgets/info_models.py` (missing description/creator -> N/A).
- **Depends on:** None
- **Acceptance:** Complete and missing-field cases return expected values.
- **Evidence:** New unit tests pass.

#### Task 3: Publication map tree
- **Model:** Luna 5.6
- **Estimate:** ~60 lines incl. tests
- **Files:** `rana_qgis_plugin/widgets/publication_info_models.py`, `tests/widgets/test_publication_info_models.py`
- **Description:** `MapNode` and `get_map_tree()` for nested maps/folders/layers; layer data type from `files_by_id`.
- **Depends on:** Task 2
- **Acceptance:** Nested structure and data types are correct.
- **Evidence:** Unit tests pass.

#### Task 4: Map tree edge cases
- **Model:** Haiku 5.5
- **Estimate:** ~30 lines incl. tests
- **Files:** `rana_qgis_plugin/widgets/publication_info_models.py`, `tests/widgets/test_publication_info_models.py`
- **Description:** No-version case (empty tree), `maps_failed` flag (empty tree) and `file_missing` flag on layers.
- **Depends on:** Task 3
- **Acceptance:** Missing version and missing file are represented distinctly.
- **Evidence:** Unit tests pass.

### Widgets

#### Task 5: General widget, basic fields [P]
- **Model:** Haiku 5.5
- **Estimate:** ~50 lines
- **Files:** `rana_qgis_plugin/widgets/publication_info_dialog.py` (new)
- **Description:** `PublicationGeneralWidget`: name, created, creator avatar + name, updated date.
- **Depends on:** Task 2
- **Acceptance:** Widget renders a general-info object, N/A in red when missing.
- **Evidence:** Offscreen widget test passes.

#### Task 6: Markdown description
- **Model:** Haiku 5.5
- **Estimate:** ~40 lines
- **Files:** `rana_qgis_plugin/widgets/publication_info_dialog.py`
- **Description:** Render description with mistune and auto-linked URLs (copied from legacy, not imported).
- **Depends on:** Task 5
- **Acceptance:** Markdown and bare URLs render; empty description shows N/A.
- **Evidence:** Widget test passes.

#### Task 7: Maps widget
- **Model:** Luna 5.6
- **Estimate:** ~70 lines
- **Files:** `rana_qgis_plugin/widgets/publication_info_dialog.py`
- **Description:** `PublicationMapsWidget`: read-only Name/Type tree, bold maps, folder/type icons, all expanded; "No published version", "Maps could not be loaded" and "File not found" states.
- **Depends on:** Tasks 3, 4
- **Acceptance:** Tree matches the model; empty states shown.
- **Evidence:** Widget test checks rows/columns and empty text.

### Dialog

#### Task 8: Dialog skeleton
- **Model:** Luna 5.6
- **Estimate:** ~50 lines
- **Files:** `rana_qgis_plugin/widgets/publication_info_dialog.py`, `tests/widgets/test_publication_info_dialog.py` (new)
- **Description:** `PublicationInfoDialog(InfoDialog)` with `setup_boxes()` and `populate()`; tested with a stubbed `fetch`.
- **Depends on:** Tasks 1, 5, 6, 7
- **Acceptance:** Dialog populates both boxes from a model.
- **Evidence:** Dialog test passes.

#### Task 9: Fetch and error handling
- **Model:** Sonnet 5.5
- **Estimate:** ~70 lines incl. tests
- **Files:** `rana_qgis_plugin/widgets/publication_info_dialog.py`, `tests/widgets/test_publication_info_dialog.py`
- **Description:** `fetch()` calls `get_publication_details`, `get_publication_version_details(latest=True)`, `get_publication_version_files`, with the error handling and messages from "Error handling" in `design.md` (modelled on `FileInfoDialog`/`SchematisationFileInfoDialog`): details failure aborts; version 404 -> `version=None`, no error; other version/files failures show the error label and still return a model with `maps_failed=True`.
- **Depends on:** Task 8
- **Acceptance:** Success, version 404, details failure, version/files failure (General still shown) and no connection behave per design.
- **Evidence:** Tests patch the three `api` functions (raising `RanaFetchError(msg, url, params, status)` / `NetworkUnavailableError`) and assert the model, error label text, emitted signals that files are not fetched on 404, and that General is still populated when version/files fail.

### Integration

#### Task 10: Wire `PUBLICATION_INFO`
- **Model:** Haiku 5.5
- **Estimate:** ~40 lines
- **Files:** `rana_qgis_plugin/data_items/publication_items.py`
- **Description:** Context action opens `PublicationInfoDialog(publication, project, error_signals, loader, parent).exec()`.
- **Depends on:** Task 9
- **Acceptance:** Action opens the dialog.
- **Evidence:** Unit tests + pre-commit pass; manual UI test below.

## Notes
- Parallel: Tasks 1 and 2 are independent; Task 5 can run alongside Tasks 3-4.
- Manual UI testing: Publication > Publication info: with/without description, nested folders, no version, refresh offline; plus file info dialog regression.
- Models: Haiku 5.5 (cheapest) for mechanical tasks, Luna 5.6 for medium, Sonnet 5.5 for risky refactor/error semantics (1, 9). If a task fails its tests twice, escalate one tier. Review tasks 1 and 9 with Sonnet.
- Out of scope: thumbnail, open/save actions, More-information box, per-layer descriptors.
- Only new abstraction is `InfoDialog` (decision 20261202-1000). No E2E tests proposed.

## Progress
- [x] Task 1: Extract generic InfoDialog
- [x] Task 1b: Extract shared info_models
- [ ] Task 2: Publication general info
- [ ] Task 3: Publication map tree
- [ ] Task 4: Map tree edge cases
- [ ] Task 5: General widget, basic fields
- [ ] Task 6: Markdown description
- [ ] Task 7: Maps widget
- [ ] Task 8: Dialog skeleton
- [ ] Task 9: Fetch and error handling
- [ ] Task 10: Wire PUBLICATION_INFO
