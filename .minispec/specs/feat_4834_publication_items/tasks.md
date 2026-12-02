---
feature: feat_4834_publication_items
status: planned
created: 2026-11-30
chunk_size: adaptive
total_tasks: 14
estimated_lines: 600
---

# Publication Browser Items Tasks

## Model guidance

Suggested models are defaults, not requirements. Switch models when a task
turns out to be more complex or simpler than expected.

## Overview

Implements `design.md`: restructure file data items into `file_items.py`, then add
publication browser items (root, publication, folder/map, layer) bottom-up in
`data_items/publication_items.py`. Tasks are ~50 lines max; where functionality cannot
be split further, code and tests are separate tasks.

Tests live in `tests/data_items/` and follow the existing style (real
`QgsDataItem` parents, `qgis_application` fixture, `MagicMock` loader, API functions
patched at the `publication_items` module level).

## Task List

### Restructure

#### Task 1: Move file data items into file_items module
- **Suggested model:** Luna 5.6
- **Estimate:** mechanical move (~0 net new lines)
- **Files:** `rana_qgis_plugin/data_items/file_items.py` (new),
  `folder_item.py` / `file_item.py` / `layer_item.py` (removed), `project_item.py`,
  `gui_provider.py`, `table_item.py`, `tests/data_items/test_file_items.py` (new, from
  `test_folder_item.py` + `test_file_item.py`), `tests/data_items/test_gui_provider.py`,
  `e2e/test_datasource.py`, `e2e/test_file_history.py`, `e2e/test_layer_sync.py`,
  `doc/rana_datasource.md`, `doc/schematisation_wizard.md`, `doc/scenario_results.md`,
  `doc/schematisation_lifecycle.md`
- **Description:** Move `RanaFolderDataItem` (→ `RanaFileFolderDataItem`),
  `RanaFilesDataItem`, `RanaFileDataItem`, `RanaLayerDataItem`
  (→ `RanaFileLayerDataItem`) into `file_items.py`. Drop the function-local import in
  the layer item's `handleDoubleClick`. `table_item.py` keeps its function-local import
  (circular: `file_items` imports `table_item`), now from `file_items`. Update e2e
  imports/class names and the module/class references in `doc/` (names only, no new
  content). No behaviour change. Commit: "Move file data items into file_items module".
- **Depends on:** None
- **Acceptance:** No references to old modules/names remain outside `legacy/`
- **Evidence:** `pytest tests -q` passes; pre-commit passes;
  `grep -rnE --exclude-dir=__pycache__ "data_items[./](folder_item|file_item|layer_item)\b|RanaLayerDataItem|RanaFolderDataItem" rana_qgis_plugin tests e2e doc | grep -v legacy`
  is empty (e2e itself runs in CI)

### Shared

#### Task 2: Publication action labels and not-available notice [P]
- **Suggested model:** Haiku 5.5
- **Estimate:** ~20 code + ~25 test
- **Parallel:** Can run with Task 1
- **Files:** `rana_qgis_plugin/data_items/rana_actions.py`,
  `rana_qgis_plugin/data_items/publication_items.py` (new),
  `tests/data_items/test_publication_items.py` (new)
- **Description:** Add `RanaAction` members `CREATE_PUBLICATION` ("Create
  publication"), `PUBLICATION_INFO` ("Publication info"). Add `notify_not_available(loader, action)` calling
  `loader.communication.bar_info(f"{action.value} is not available yet")`.
- **Depends on:** None
- **Acceptance:** Notice text contains the action label
- **Evidence:** Publication item action tests cover the notification behavior

### Layer item

#### Task 3: RanaPublicationLayerDataItem
- **Suggested model:** Sonnet 5.5
- **Estimate:** ~35
- **Files:** `rana_qgis_plugin/data_items/publication_items.py`
- **Description:** Leaf item holding layer entry + resolved file dict (or `None`).
  File found: `setIconName(get_file_icon_name(file["data_type"]))` and an "Open" action
  → `notify_not_available`. File missing: `setIconName("mIconWarning.svg")`, tooltip
  "File not found", no "Open" action. No `QIcon` creation in the constructor
  (`createChildren` runs off the GUI thread). `handleDoubleClick` implements OPEN_IN_QGIS (as `RanaFileLayerDataItem` does): when the file exists it calls `notify_not_available` and returns `True`, otherwise `False`; the "Open" action calls `handleDoubleClick`.
  Path given by caller.
- **Depends on:** Task 2
- **Acceptance:** Item constructs for both kinds with correct icon name/tooltip/actions
- **Evidence:** Task 4 tests pass

#### Task 4: Tests for publication layer item
- **Suggested model:** Haiku 5.5
- **Estimate:** ~40
- **Files:** `tests/data_items/test_publication_items.py`
- **Description:** File found → no tooltip, "Open" triggers
  `bar_info`; file missing → "File not found" tooltip, no "Open" action; double-click
  behaves like Open. Icon names are not asserted (existing item tests don't either).
- **Depends on:** Task 3
- **Evidence:** `pytest tests/data_items/test_publication_items.py -q` passes

### Folder / map item

#### Task 5: RanaPublicationFolderDataItem and subtree builder
- **Suggested model:** Luna 5.6
- **Estimate:** ~50
- **Files:** `rana_qgis_plugin/data_items/publication_items.py`
- **Description:** Module-level `build_layer_items(parent, loader, layers, files_by_id)`
  creating folder/layer children in API order (sort key from index), paths
  `<parent>/<index>:<QgsDataItem.pathComponent(name)>`. A layer's file is
  `files_by_id.get(layer["file_path"])` (as legacy `MapCollector.collect_map_data` in
  `legacy/widgets/publication_view.py`). `RanaPublicationFolderDataItem`
  (used for maps and folders): not Fertile, children added at construction via the
  builder, state `Populated`; icon `dir_icon` created lazily in `icon()`; path segment
  supplied by caller (maps: `map:<map_id>`). `actions`: "Open" →
  `notify_not_available`.
- **Depends on:** Task 3
- **Acceptance:** Nested folders/layers built from a version-like dict
- **Evidence:** Task 6 tests pass

#### Task 6: Tests for folder item and builder
- **Suggested model:** Haiku 5.5
- **Estimate:** ~50
- **Files:** `tests/data_items/test_publication_items.py`
- **Description:** API order preserved; same-name siblings (folder+layer, two folders)
  get unique paths; names with `/` don't add path levels; nested folders; layer with
  unknown `file_path` → missing kind; "Open" triggers `bar_info`.
- **Depends on:** Task 5
- **Evidence:** tests pass

### Publication item

#### Task 7: RanaPublicationDataItem.createChildren
- **Suggested model:** Luna 6
- **Estimate:** ~50
- **Files:** `rana_qgis_plugin/data_items/publication_items.py`
- **Description:** Fertile + Collapse (no `RefreshChildrenWhenItemIsRefreshed`); path
  `<parent>/<publication id>`. `createChildren`: `get_publication_version_details(id,
  latest=True)` (version choice held in one place), then
  `get_publication_version_files(id, version["version"])` → `files_by_id`; one
  `RanaPublicationFolderDataItem` per map. Errors:
  `NetworkUnavailableError` → `QgsErrorItem("No connection to Rana")` +
  `connection_lost`; `RanaFetchError` with `status_code == 404` on version → info item
  "No published version"; other `RanaFetchError` on version, or on files →
  `QgsErrorItem("Failed to load publication")` + `fetch_error_occurred`.
- **Depends on:** Task 5
- **Acceptance:** Children built from mocked API; error paths return expected items
- **Evidence:** Task 8 tests pass

#### Task 8: Tests for publication createChildren
- **Suggested model:** Sonnet 5.5
- **Estimate:** ~50
- **Files:** `tests/data_items/test_publication_items.py`
- **Description:** Happy path (maps with `map:<map_id>` paths, files resolved);
  network error; version 404 → info item, no signal; other version fetch error and
  files fetch error → error item + `fetch_error_occurred`.
- **Depends on:** Task 7
- **Evidence:** tests pass

#### Task 9: Publication equal() and actions
- **Suggested model:** Sonnet 5.5
- **Estimate:** ~35
- **Files:** `rana_qgis_plugin/data_items/publication_items.py`
- **Description:** `equal()` = default and same path/class. For an already-populated
  item, re-fetches the latest version via `get_publication_version_details(id,
  latest=True)` and compares it to the version the existing tree was built from
  (`other.built_version`, the existing item (QGIS calls `new.equal(existing)`), set only on a fully successful `createChildren()`): keep
  if the version matches, replace if it changed or the last build failed
  (including "no published version"), and keep (fail-safe) if the check itself
  errors. Unpopulated items are always kept (nothing built to go stale). A
  name-only change updates the displayed name in place (`setName()` + adopt the
  new `publication` dict) instead of forcing a replace.
  Actions: "Publication info" → `notify_not_available`; "Open" → `open_all_layers()`
  (opens immediately if populated, otherwise populates in the background without
  expanding the item and opens when it becomes Populated);
  "Open in Rana (web)" → `{base_url()}/{get_tenant_id()}/projects/{slug}?tab=3&publication={id}`;
  "Refresh" → `depopulate()` then `refresh()`.
- **Depends on:** Task 7
- **Evidence:** Task 10 tests pass

#### Task 10: Tests for publication equal() and actions [P]
- **Suggested model:** Haiku 5.5
- **Estimate:** ~40
- **Parallel:** Can run with Tasks 11–12
- **Files:** `tests/data_items/test_publication_items.py`
- **Description:** `equal()` true for identical unpopulated items; a name-only
  change on an unpopulated item is kept and updates the displayed name; for a
  populated item, true when the fetched latest version matches `built_version`,
  false when it differs or the last build failed (including "no published
  version", to confirm a later real version is picked up), true (kept) when the
  version-check fetch raises; web URL opened (patch `QDesktopServices.openUrl`);
  placeholders trigger `bar_info`; Refresh depopulates and refreshes.
- **Depends on:** Task 9
- **Evidence:** tests pass

### Publications root

#### Task 11: RanaPublicationsDataItem [P]
- **Suggested model:** Luna 5.6
- **Estimate:** ~45
- **Parallel:** Can run with Tasks 9–10
- **Files:** `rana_qgis_plugin/data_items/publication_items.py`
- **Description:** Fertile + Collapse + `RefreshChildrenWhenItemIsRefreshed`; path
  `<project path>/publications`, display "Publications", sorts after Files.
  `createChildren`: `get_project_publications(project_id)["items"]` → publication
  items sorted by name; errors as in Task 7 ("Failed to load publications"). Actions:
  "Create publication" → `{base_url()}/{get_tenant_id()}/projects/{slug}?tab=3&creating=true`;
  "Refresh" → `refresh()`.
- **Depends on:** Task 7
- **Evidence:** Task 12 tests pass

#### Task 12: Tests for publications root
- **Suggested model:** Haiku 5.5
- **Estimate:** ~35
- **Files:** `tests/data_items/test_publication_items.py`
- **Description:** Sorted children; network/fetch errors → error items + signals;
  create URL opened; Refresh action present.
- **Depends on:** Task 11
- **Evidence:** tests pass

### Integration

#### Task 13: Add Publications to the project item
- **Suggested model:** Sonnet 5.5
- **Estimate:** ~10 code + ~15 test
- **Files:** `rana_qgis_plugin/data_items/project_item.py`,
  `tests/data_items/test_project_item.py`
- **Description:** `RanaProjectDataItem.createChildren` returns `[Files,
  Publications]`; ensure Files sorts first (sort keys).
- **Depends on:** Tasks 1, 11
- **Acceptance:** Manual UI check per `design.md` Testing section
- **Evidence:** tests pass; manual Browser check done

### Documentation

#### Task 14: Document publication items in doc/rana_datasource.md
- **Suggested model:** Haiku 5.5
- **Estimate:** ~40 lines of docs
- **Files:** `doc/rana_datasource.md`
- **Description:** Extend the class diagram with the publication items and add a
  "Publications" section: tree (root → publication → map/folder → layer), latest
  version only, two fetches on publication expand and eager subtree, file lookup and
  "File not found" layers (no Open), item paths, refresh behaviour (replace changed
  publications; manual publication refresh rebuilds), placeholder actions and web links.
  Link the relevant decisions.
- **Depends on:** Task 13
- **Acceptance:** Doc matches the implemented behaviour

## Notes

- Refresh on maps/folders deliberately omitted (deviation from ticket text) — mention in PR.
- Focus-regain refresh needs no new code (cascade from `RanaQgisPlugin.eventFilter`).
- Multi-selections containing publication items get an empty context menu
  (`classify_selection` → `INVALID_MULTI`); no change needed.
- Corrected assumption (see `../../knowledge/decisions/20261130-1600-publication-refresh-scope.md`):
  `published_version`, not `updated_at`, is the refresh-detection field.
- Legacy references: `legacy/widgets/publication_view.py` (`collect_map_data`,
  `update_publication`, `open_in_rana`), `legacy/widgets/publications_browser.py`
  (`create_publication_online`). Copy where clean; use current `api.py` error handling.
- Deferred: wiring open/open all/open all maps/publication info; "changed on Rana"
  marker; version selection; non-file layer types.

## Progress
- [x] Task 1: Move file data items into file_items module
- [x] Task 2: Publication action labels and not-available notice
- [x] Task 3: RanaPublicationLayerDataItem
- [x] Task 4: Tests for publication layer item
- [x] Task 5: RanaPublicationFolderDataItem and subtree builder
- [x] Task 6: Tests for folder item and builder
- [x] Task 7: RanaPublicationDataItem.createChildren
- [x] Task 8: Tests for publication createChildren
- [x] Task 9: Publication equal() and actions
- [x] Task 10: Tests for publication equal() and actions
- [x] Task 11: RanaPublicationsDataItem
- [x] Task 12: Tests for publications root
- [x] Task 13: Add Publications to the project item
- [x] Task 14: Document publication items in doc/rana_datasource.md
