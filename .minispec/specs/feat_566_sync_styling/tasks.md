---
feature: feat_566_sync_styling
status: planned
created: 2026-12-14
chunk_size: adaptive
total_tasks: 14
estimated_lines: 690
---

# Publication Style Sync Tasks

## Overview

Implements `design.md`: dirty tracking and badge for opened publication layers,
manual style sync from the layer panel (one new publication version per publication,
Overwrite/Cancel on conflicts), and publication layers in the removal/close prompts.
One PR, three slices (S1 tasks 1–2, S2 tasks 3–12, S3 task 13, docs task 14). Every
task leaves the suite green and is committable on its own. Tests are bundled with
each task.

Reused as is: `StyleUploadTask` and the style builders, `make_publication_style_upload_item`,
`upload_publication_version`, `ConflictError`, `capture_layer_styles`, `busy_cursor`,
`LayerLockRegistry`, `SyncDialog`, `IndicatorManager`.

## Model assignment

- **Haiku 5.5 · build agent**: one-off task delegated to `build-subagent` with Haiku 5.5; small, fully specified, local to one or two files.
- **Luna 5.6 · main agent**: done by the main agent; needs context from surrounding code or several modules, moderate risk.
- **Sonnet 5.5 · switch**: switch the session to Sonnet 5.5; orchestration or correctness-critical flow with subtle lifecycle/error paths.

Summary: Haiku – Tasks 1–6; Luna – Tasks 7, 8, 11, 12, 14; Sonnet – Tasks 9, 10, 13.

## Task List

### S1 – Dirty tracking and badge

#### Task 1: `has_unsynced_style` for publication layers
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · build agent — two small predicates; exact spec, existing tests to mirror
- **Files:** `layer_management/layer_manager.py`, `layer_management/layer_sync_state.py`, tests
- **Description:** Add `is_rana_publication_linked(layer)` (complete `RanaPublicationLayerRef`). `has_unsynced_style` is true for file- or publication-linked layers with `rana/style_dirty`. `layer_sync_state` (data) stays file-only, so `should_badge` picks up publication styles without further changes.
- **Depends on:** None
- **Acceptance:** publication layer with `rana/style_dirty` → `has_unsynced_style` and `should_badge` true; without the flag false; data state of a publication layer is `CLEAN`.
- **Evidence:** unit tests pass.

#### Task 2: Style-only dirty tracking on publication open
- **Estimate:** ~40 lines
- **Model:** Haiku 5.5 · build agent — split one function, two call sites; ordering after QML is spelled out
- **Files:** `layer_management/layer_dirty_flags.py`, `layer_management/layer_manager.py`, tests
- **Description:** Split `attach_style_dirty_tracking(layer)` (only `styleChanged` → `rana/style_dirty`) out of `attach_dirty_tracking`, which calls it. `open_rana_publication_vector_layer` and `open_rana_publication_raster` call it after the QML is applied and the ref is written. WMS layers do not.
- **Depends on:** Task 1
- **Acceptance:** opened publication vector/raster is not dirty; a style change makes it dirty and the badge appears on the layer and its ancestor groups; WMS layer never dirty; file layers unchanged.
- **Evidence:** unit tests pass (open → clean, `emitStyleChanged()` / renderer change → dirty).

### S2 – Manual sync

#### Task 3: Opening reads `properties.style_id` [P]
- **Estimate:** ~15 lines
- **Model:** Haiku 5.5 · build agent — one-line read change plus test
- **Files:** `data_items/publication_items.py`, tests
- **Description:** `open_request` takes `style_id` from `layer["properties"]["style_id"]` (missing/`None` properties → `None`) instead of the deprecated top-level `style_id`. No fallback.
- **Depends on:** None
- **Acceptance:** request carries `properties.style_id`; a node with only a top-level `style_id` gives `None`.
- **Evidence:** unit tests pass.

#### Task 4: Conflict details [P]
- **Estimate:** ~25 lines
- **Model:** Haiku 5.5 · build agent — extend the exception; shapes given in design
- **Files:** `utils/api.py`, tests
- **Description:** `ConflictError` also carries `version` from the `PublicationVersionConflict` detail (409 of `POST versions`). The pre-check uses `get_publication_version_details(id, latest=True)` directly; callers keep raw API metadata and format timestamps for presentation. Base content uses `get_publication_version_details(id, version, latest=False)`.
- **Depends on:** None
- **Acceptance:** 409 detail fields end up on the exception; latest and fixed-version details are fetched through `get_publication_version_details`.
- **Evidence:** unit tests pass (network layer stubbed at `NetworkManager`/`simple_fetch` level only).

#### Task 5: Version payload with new style ids [P]
- **Estimate:** ~30 lines
- **Model:** Haiku 5.5 · build agent — pure function with parametrized tests; key format and rules are exact
- **Files:** `utils/publication_version.py`, tests
- **Description:** Variant of `find_publication_map_layer_from_tree` that walks a version by node path keys (`<index>:<name>`, index into `maps` / `layers`, name checked). `copy_publication_version_with_style_ids(base, style_ids_by_node_path, version) -> payload`: `copy.deepcopy(base)`, set `properties.style_id` (create `properties` if `None`), set `version`. The read shape is posted as is (legacy behaviour).
- **Depends on:** None
- **Acceptance:** nested folders and same-named siblings resolve to the right node; an unresolved path raises `ValueError`; base dict is not modified.
- **Evidence:** parametrized unit tests pass.

#### Task 6: Style ids from the upload [P]
- **Estimate:** ~25 lines
- **Model:** Haiku 5.5 · build agent — one API return value and a local change in `StyleUploadTask.run`, no threading changes
- **Files:** `utils/api.py`, `workers/styling.py`, tests
- **Description:** `upload_publication_style` returns the style id: the 201 body is a plain string per the API spec; return type `str`, raise `RanaUploadError` when the body is not a non-empty string. `StyleUploadTask` stores each item's `upload_func` return value per item index; failed items have none. File uploads unaffected.
- **Depends on:** None
- **Acceptance:** upload returns the id string, bad body raises; after `run()`, results available per item; failures still in `failed_items`.
- **Evidence:** unit tests pass (real `StyleUploadTask.run` with stub upload funcs; API stubbed at `NetworkManager`).

#### Task 7: Publication sync helpers
- **Estimate:** ~30 lines
- **Model:** Luna 5.6 · main agent — needs the group tagging/matching of `find_or_create_publication_groups` and ref lookup
- **Files:** `layer_management/layer_manager.py`, `layer_management/sync_lock.py`, tests
- **Description:** `opened_publication_version(layer)` reads `rana/publication_version` directly from the layer so reparenting does not break lookup. `set_opened_publication_version(project_id, publication_id, version)` updates matching publication layers and the publication root metadata; publication roots are matched by stable Rana metadata, not display names. Publication open paths stamp the layer. The syncing mark uses the existing `sync_key(project_id, publication_id)`; no new key function. Rename `sync_key`'s second parameter to `resource_id` and make its docstring cover files and publications (callers use positional arguments).
- **Depends on:** None
- **Acceptance:** layer and publication-root metadata round-trip on real layer trees, including reparenting/renaming; missing layers/groups are harmless.
- **Evidence:** unit tests pass.

#### Task 8: Capture, select and dispatch publication style items
- **Estimate:** ~60 lines
- **Model:** Luna 5.6 · main agent — mirrors `capture_style_items`/`select_items`/`dispatch_style_items`; needs the file flow in view
- **Files:** `utils/data_models.py`, `layer_management/layer_tree_menu.py`, `layer_management/sync_prompt_dialog.py`, tests
- **Description:** `PublicationStyleTarget(publication_id, opened_version, node_path)` and optional `StyleUploadItem.publication`. `capture_publication_style_items(layers, for_close=False)`: one item per dirty publication layer via `make_publication_style_upload_item` (opened version from Task 7), `LiveLayerSource([layer])` or `capture_layer_styles([layer])` when `for_close`; layers without an opened version are skipped. `select_items` keys style items through one helper (file items as now, publication items `SyncFileKey(project_id, "<publication_id>:<node_path>")`). `dispatch_style_items` sends file items to `upload_styles`, publication items to `loader.sync_publication_styles`, and returns the file style task.
- **Depends on:** Task 7
- **Acceptance:** captured items carry target and snapshot when `for_close`; only selected publication keys are returned, others' snapshots discarded; mixed lists are routed to the right loader method.
- **Evidence:** unit tests pass (real layers and layer tree; loader is a recording stub, it is the boundary).

#### Task 9: Loader – start a publication sync
- **Estimate:** ~90 lines
- **Model:** Sonnet 5.5 · switch — orchestration across API, prompts, guard lifecycle and one task per publication; error paths must not leak the syncing mark or snapshots
- **Files:** `loader.py`, tests
- **Description:** `Loader.sync_publication_styles(items)`: group items by `item.publication.publication_id`; per publication: acquire `sync_key(project_id, publication_id)`, refuse when held ("A sync is already in progress.", discard its snapshots); under `busy_cursor()`: pre-check latest vs opened (Task 4); on conflict restore the cursor and show the Overwrite/Cancel prompt (text from design) – Cancel releases the key, discards the snapshots and skips; under `busy_cursor()`: fetch base content and `prepare_style_items`; start **one `StyleUploadTask` per publication** carrying the per-publication context (opened version, chosen target, base, node paths). Any exception releases the key and discards the snapshots.
- **Depends on:** Tasks 4, 6, 8
- **Acceptance:** guard, prompt branches (no conflict / Overwrite / Cancel) and task start per publication; other publications continue when one is cancelled; no key or snapshot left after cancel/error.
- **Evidence:** unit tests pass (API calls stubbed; prompt answer injected).

#### Task 10: Loader – complete a publication sync
- **Estimate:** ~80 lines
- **Model:** Sonnet 5.5 · switch — correctness-critical: 409 loop, all-or-nothing, per-node dirty clearing, termination; the 'bar stays dirty' guarantee lives here
- **Files:** `loader.py`, tests
- **Description:** On task completion: any failed item → no version, all layers stay dirty, report. Otherwise `copy_publication_version_with_style_ids` (raises on an unresolved node: nothing is posted, layers stay dirty) → `upload_publication_version` with `opened + 1` (or `latest + 1` after Overwrite), under `busy_cursor()`; on `ConflictError` restore the cursor and show the prompt with its details, Overwrite re-fetches latest and posts `latest + 1`, Cancel stops (never the same number twice). On success: stamp the group, clear `rana/style_dirty` only for the synced node paths (layers looked up again; absent layers are a no-op). Always release the key; a terminated task does the same.
- **Depends on:** Tasks 5, 9
- **Acceptance:** foo synced/bar not → bar still dirty; 409 → prompt → new number; failure → no post; stamp updated.
- **Evidence:** unit tests pass.

#### Task 11: Publication layers as style entries in `SyncChanges` [P]
- **Estimate:** ~40 lines
- **Model:** Luna 5.6 · main agent — fits publication refs into `SyncFileKey` and display paths; test with real `SyncDialog`
- **Files:** `layer_management/sync_changes.py`, `layer_management/layer_manager.py`, tests
- **Description:** `SyncChanges.from_layers` turns dirty publication layers into style entries: key `SyncFileKey(project_id, "<publication_id>:<node_path>")`, path `publications/<publication>/<map>/<folder…>/<layer>` (display names from the layer tree). The `ChangedFile` is built directly with `layers=()` (not via `group_files`, which would list the layer again beneath itself). The row icon is the layer's own icon (`layer_icon_type(layer)`: point, line, polygon, raster), not a file icon. `RanaPublicationLayerRef` gets optional `project_name` (`rana/project_name`), written on open, so the project row shows the name. Publication entries have a separate **Publication styles** section in `SyncDialog`; both file and publication entries remain `SyncKind.STYLE` for selection and dispatch.
- **Depends on:** Task 1
- **Acceptance:** dialog built from these changes shows the project name, publication/map/folder rows as tri-state parents and each layer as a checkable leaf with its layer icon and without child rows; `selected(SyncKind.STYLE)` returns the layer keys.
- **Evidence:** unit tests pass (real `SyncDialog`).

#### Task 12: Context menu on publication layers and groups
- **Estimate:** ~80 lines
- **Model:** Luna 5.6 · main agent — extends existing menu logic (node types, multi-select, enable state) and wires dialog → dispatch
- **Files:** `layer_management/layer_tree_menu.py`, tests
- **Description:** Today `on_context_menu` only reacts to a single group (`currentNode()`), and publication groups get a separator with no actions after it. Add a publication branch that runs before the file branch: take `view.selectedNodes()` (layer and group nodes), collect their publication layers (`collect_all_layers` for groups); when there are any, add "Sync style to Rana" (one layer node selected) / "Sync styles to Rana" (otherwise) and do not add the file-sync separator/actions for publication groups. Disabled when no collected layer is dirty or any involved publication's `sync_key` is held. Triggered: `capture_publication_style_items(dirty layers)` → `SyncDialog` with `SyncChanges.from_layers(..., {SyncKind.STYLE})` → `select_items` → `dispatch_style_items`. File groups and schematisation groups behave as before; a mixed file/publication selection only offers the publication action for its publication layers.
- **Depends on:** Tasks 8, 9, 11
- **Acceptance:** action label/state for layer, folder, map, publication, `publications` root and multi-selection over two publications; deselected layers are not dispatched; file group menu unchanged.
- **Evidence:** unit tests pass (real layer tree; selected nodes injected via the view).

### S3 – Automatic prompts

#### Task 13: Removal and close prompts include publication layers
- **Estimate:** ~100 lines
- **Model:** Sonnet 5.5 · switch — removal/close signal sequencing (`is_clearing`, deferred flush, layers gone at flush time) is subtle
- **Files:** `layer_management/close_sync_prompt.py`, tests
- **Description:** Same as file groups. `find_dirty_groups` also returns the dirty publication layers among the given layer ids (`should_badge`), marking them prompted. `queue_prompt_for_layer_ids` captures them with `capture_publication_style_items(layers, for_close=True)` into `_pending_style_items` and merges their `SyncChanges` while they are alive; the deferred flush and `prompt_and_dispatch` then work unchanged (a removal with only publication layers prompts too, because the items are in `style_items`). `ProjectCloseSyncPrompt`/`prompt_to_sync_groups` collects all dirty publication layers and captures them the same way. Selected items go through `select_items`/`dispatch_style_items` (Task 8).
- **Depends on:** Tasks 8, 10, 11
- **Acceptance:** removing a dirty publication layer/group prompts once, also with no dirty files; closing with dirty file and publication layers shows one dialog; "Continue without syncing" dispatches nothing and discards all snapshots.
- **Evidence:** unit tests pass.

### Finish

#### Task 14: Docs
- **Estimate:** docs only
- **Model:** Luna 5.6 · main agent — needs the implemented behaviour across tasks to document accurately
- **Files:** `doc/dirty_tracking.md`, `doc/layer_management.md`, `doc/styling_workers.md`, `doc/sync_locking.md`
- **Description:** Publication style dirty tracking, capture/select/dispatch, sync flow (versions, conflicts, post-state), sync-in-progress guard per publication, prompts.
- **Depends on:** Tasks 1–13
- **Acceptance:** docs match the implemented behaviour.
- **Evidence:** reviewed in PR.

## Notes

- Parallel groups: {3, 4, 5, 6, 7, 11} after S1 (Tasks 4 and 6 both touch `utils/api.py`, different functions); then 8 → 9 → 10; 12 after 9 and 11; 13 after 10 and 11.
- Publication style sync follows the file style flow: capture (live or snapshot) → `SyncDialog` → `select_items` → `dispatch_style_items`.
- Busy cursor (`busy_cursor()`) around every main-thread network call of the flow; restored while a prompt is shown.
- Payload: the read shape of the version is posted as is, as legacy does. If the server rejects it (`files` / `maps` read vs input schema), add a conversion in Task 5.
- Node path keys are `<index>:<name>`; Task 5 uses the index and checks the name.
- Unit tests stub only the network boundary; layer trees, layers and `SyncDialog` are real (constitution III).
- Deferred (design "Out of Scope"/"Known Gaps"): open-time version rule, Browser sync action, Browser patch after sync, edits during a running sync.

## Manual test paths

See `design.md` → "Manual test paths".

## Progress

- [x] Task 1: `has_unsynced_style` for publication layers
- [x] Task 2: Style-only dirty tracking on publication open
- [x] Task 3: Opening reads `properties.style_id`
- [x] Task 4: Conflict details
- [x] Task 5: Version payload with new style ids
- [x] Task 6: Style ids from the upload
- [x] Task 7: Publication sync helpers
- [x] Task 8: Capture, select and dispatch publication style items
- [x] Task 9: Loader – start a publication sync
- [x] Task 10: Loader – complete a publication sync
- [x] Task 11: Publication layers as style entries in `SyncChanges`
- [x] Task 12: Context menu on publication layers and groups
- [x] Task 13: Removal and close prompts include publication layers
- [ ] Task 14: Docs
