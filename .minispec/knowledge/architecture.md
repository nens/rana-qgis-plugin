# Architecture

## Rana browser and schematisation integration

Rana resources are exposed through QGIS data items. Opening resources flows
through the `Loader` and a QGIS task, then delegates layer creation to the
module-level functions in `layer_management/layer_manager.py`
(`open_rana_file_*`, `open_rana_publication_*`, `open_rana_schematisation`), which
find or create the layer-tree groups and add the layer. Schematisations use the
same orchestration but resolve revision metadata and local working paths before
downloading.

Scenario result opens use the same current-loader and `QgsTask` path. Individual
opens use the result-selection dialog; multi-select and folder operations use
default raw and attached-result downloads. Completion groups files by scenario
and invokes Results Analysis once per scenario.

Loaded resources are identified in the layer tree through custom properties on
their groups/layers. Layer-tree actions are registered centrally by
`LayerTreeMenuProvider`. Long-running downloads and uploads use `QgsTask`; Qt UI
and layer-tree mutations remain on the main thread.

## Browser item families

Browser items are grouped per family in one module each:
`data_items/file_items.py` (Files root, file folders, files, file layers) and
`data_items/publication_items.py` (Publications root, publications, maps/folders,
publication layers). `table_item.py` stays separate. Context-menu labels for both
families live in `FileAction` (`data_items/file_actions.py`).

Publications show the latest version. Only the publication item fetches (version
details + version files) and builds its whole subtree eagerly (maps/folders are
non-Fertile). Publication contents are never merged on refresh: a publication whose
`updated_at`/name changed is replaced as a whole; manual publication refresh
depopulates and rebuilds.

Opened publication layers live under `<project>/publications/<publication>/...`,
mirroring the Browser. Each group is identified by a `PathSegment(key, name)`: the
key (`<index>:<name>` for maps, folders and layers, so same-named siblings stay
apart) is stored as `rana/path_segment` and the name is what the layer panel shows.
Layers carry a `RanaPublicationLayerRef` (publication id, node path built from the
keys of map, folders and layer, file refs). Each publication layer carries the opened version as its own stamp; the publication group and root groups mirror it.
Which nodes are openable is decided by one function, `publication_open_kind`. Vector
publication layers are read-only.

Browser items only build `OpenPublicationLayerRequest`s and hand all of them to
`Loader.open_publication_layers` at once, for a double-click as well as for bulk
Open. The loader groups requests by download target (project, publication, file),
asks for confirmation above 10 downloads, and downloads each file once per
publication; one callback then opens every layer of that file. Scenario layers stream
from WMS and are not downloaded. Publication downloads are cached under
`publications/<publication name>_<publication id>/`: data in `files/<rana file path>`,
one QML per layer in `styling/<node path keys>.qml` (no sidecars). Downloads lock on
the local data path, so they do not conflict with uploads of the same file. Download
contexts decide which style files are written where (`get_style_files()`); the
downloader only writes them (`20261210-1000-download-context-style-files`).

Publication style sync (feat_566) runs from the layer panel and the shared
`SyncDialog`/removal/close prompts. Per publication it creates a new version from the
opened version (the layer's `rana/publication_version`, see
`20261217-1000-publication-opened-version-is-layer-stamp`) with the new style ids:
pre-check against the latest version and a 409 guard, Overwrite/Cancel per
publication, then the version stamps are updated on the publication's layers and root
groups, and only the synced layers are marked clean. Not implemented yet: removal, rename and move restrictions for publication
layers (feat_567).

## File and revision history

File Browser history is exposed through the `FileAction.VERSION_HISTORY`
context-menu action. Generic files, folders, and the Files root use the Rana
project file-history endpoint. Schematisation files use the 3Di revision API.
Both sources are rendered by dialogs in
`rana_qgis_plugin/widgets/version_history_dialog.py`, structured as an
abstract `HistoryDialog` base (table, model, Refresh, error/empty-state
labels, fetch/refresh lifecycle) with two sibling subclasses:
`RanaHistoryDialog` for generic history and
`SchematisationRevisionHistoryDialog` for revisions. Neither subclass
inherits from the other; each only implements how its table is fetched and
built. The schematisation subclass preserves `Simulation` and `Rana Model`
row-action columns whose buttons follow the legacy enablement rules.
`Rana Model` (create/delete) and `Simulation` both delegate to `Loader`
methods (`start_model_tracker_process`/`delete_schematisation_revision_3di_model`
and `start_simulation`/`start_simulation_tracker_process` respectively).
`Simulation` opens the existing (already-ported, non-legacy)
`ModelSelectionDialog` → `SimulationInit` → `SimulationWizard` chain from
`rana_qgis_plugin/simulation/`, reusing the row's already-fetched revision
metadata rather than re-fetching it, then starts one Rana `simulation_tracker`
process per created 3Di simulation. Both action columns report their Rana
process link(s) through a shared `Loader.show_process_link_popup` helper.
Both subclasses
fetch their complete data set eagerly on open — `RanaHistoryDialog`
aggregates all cursor pages internally (mirroring `get_tenant_project_files()`),
and `SchematisationRevisionHistoryDialog` fetches all revisions — so neither
has a `Load more` control.

The initial revision-history version fetches all revisions synchronously
through `fetch_schematisation_revisions()` so it can calculate exact legacy
`Simulation` and `Rana Model` button enablement from the complete model count.
The method's existing behavior remains unchanged for simulation and upload
flows. Async fetching or an aggregate count endpoint is a later,
latency/API-driven optimization for either history source.

The legacy `RevisionsView` remains reference-only. Its table fields and action
column shape inform the native dialog, but its widget, legacy browser wiring,
legacy action enum, auth helper, communication object, and loader signals are
not moved into the native architecture. Current API/client and native Qt
patterns are reused instead.
