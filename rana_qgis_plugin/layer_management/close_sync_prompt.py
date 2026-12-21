"""Warn about Rana-linked file changes before they are removed or lost.

Two independent triggers share the same "ask, then dispatch or discard"
behavior (`SyncPromptAction`) but otherwise have very different mechanics:

- `ProjectCloseSyncPrompt` — whole-project clear/switch/quit. Simple: one
  synchronous scan of the whole tree, one prompt.
- `LayerRemovalSyncPrompt` — an individual dirty layer or group being removed
  while the project stays open. Needs batching/dedup because QGIS reports
  this through two signal sources that can both fire for the same removal,
  and tree-driven removal of a group fires its tree-level signal multiple
  times for one logical removal.

QGIS fires the removal signals as part of its own project-clearing sequence
too, so `LayerRemovalSyncPrompt` is given a reference to `ProjectCloseSyncPrompt`
and checks `is_clearing` to suppress itself during a clear (avoiding a
second, redundant prompt for layers already covered by the whole-project
prompt). See `doc/signals.md` for the full connection/sequence diagrams and
`doc/dirty_tracking.md` for flowcharts of each route.
"""

from collections.abc import Sequence

from qgis.core import (
    QgsLayerTreeGroup,
    QgsLayerTreeLayer,
    QgsLayerTreeNode,
    QgsMapLayer,
    QgsProject,
    QgsRasterLayer,
)
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QDialog

from rana_qgis_plugin.layer_management.layer_manager import (
    RanaFileLayerRef,
    RanaPublicationLayerRef,
    is_rana_file_linked,
    opened_publication_version,
)
from rana_qgis_plugin.layer_management.layer_sync_state import (
    LayerSyncState,
    has_unsynced_style,
    layer_sync_state,
    should_badge,
)
from rana_qgis_plugin.layer_management.layer_tree_menu import (
    LayerTreeMenuProvider,
    capture_publication_style_items,
)
from rana_qgis_plugin.layer_management.raster_dirty_evaluator import (
    evaluate_raster_data_dirty,
)
from rana_qgis_plugin.layer_management.sync_changes import (
    SyncChanges,
    SyncKind,
)
from rana_qgis_plugin.layer_management.sync_lock import SyncKey, sync_key
from rana_qgis_plugin.layer_management.sync_prompt_dialog import (
    SyncDialog,
    select_items,
)
from rana_qgis_plugin.utils.data_models import (
    StyleUploadItem,
    UploadableLayerItem,
)
from rana_qgis_plugin.workers.styling import discard_layer_sources

SYNC_NOW = "Sync changes now"
CONTINUE_WITHOUT_SYNCING = "Continue without syncing"


def file_sync_key(layer: QgsMapLayer) -> SyncKey | None:
    """Return the sync key of the Rana file a layer belongs to, if it is linked."""
    if not is_rana_file_linked(layer):
        return None
    ref = RanaFileLayerRef.from_layer(layer)
    return None if ref is None else sync_key(ref.project_id, ref.file_id)


def dirty_file_kinds(layer: QgsMapLayer) -> set[SyncKind]:
    """Return the sync kinds a linked file layer is dirty for.

    This is the single definition of "dirty" for the prompt: a file is prompted
    for, and its layers are marked prompted, exactly when this is non-empty.
    """
    kinds: set[SyncKind] = set()
    if has_unsynced_style(layer):
        kinds.add(SyncKind.STYLE)
    if layer_sync_state(layer) is LayerSyncState.DIRTY:
        kinds.add(SyncKind.DATA)
    return kinds


def unique_layers(roots: list[QgsLayerTreeGroup]) -> list[QgsMapLayer]:
    """Return every layer under the roots, once each, in tree order."""
    return list(
        {
            layer.id(): layer
            for layer in LayerTreeMenuProvider.collect_all_layers(roots)
        }.values()
    )


def collect_dirty_file_keys(
    roots: list[QgsLayerTreeGroup],
    candidate_keys: set[SyncKey] | None = None,
) -> tuple[set[SyncKey], set[SyncKey]]:
    """Return the Rana files with unsynced style and the files with dirty data.

    Each dirty layer counts for its own file, wherever it sits in the tree, so a
    dirty layer dropped into another file's group is not attributed to that
    group's file. ``candidate_keys`` restricts the result to those files.
    """
    style_keys: set[SyncKey] = set()
    data_keys: set[SyncKey] = set()
    for layer in unique_layers(roots):
        key = file_sync_key(layer)
        if key is None or (candidate_keys is not None and key not in candidate_keys):
            continue
        if isinstance(layer, QgsRasterLayer):
            evaluate_raster_data_dirty(layer)
        kinds = dirty_file_kinds(layer)
        if SyncKind.STYLE in kinds:
            style_keys.add(key)
        if SyncKind.DATA in kinds:
            data_keys.add(key)
    return style_keys, data_keys


def file_sync_changes(
    scope: list[QgsLayerTreeGroup],
    keys: set[SyncKey],
    publication_layers: list[QgsMapLayer],
    extra_roots: Sequence[QgsLayerTreeGroup] = (),
) -> SyncChanges:
    """Return the changes of the given files plus the publication layers."""
    layers = [
        layer
        for _ref, file_layers in LayerTreeMenuProvider.file_targets(
            scope, keys, extra_roots
        )
        for layer in file_layers
    ]
    return SyncChanges.from_layers(layers + publication_layers, set(SyncKind))


def collect_dirty_publication_layers(
    roots: list[QgsLayerTreeGroup],
    layer_ids: set[str] | None = None,
) -> list[QgsMapLayer]:
    """Return publication layers with unsynced styles, optionally limited to IDs.

    Layers without an opened publication version are skipped: there is no
    version to sync them to.
    """
    return [
        layer
        for layer in unique_layers(roots)
        if (layer_ids is None or layer.id() in layer_ids)
        and RanaPublicationLayerRef.from_layer(layer) is not None
        and opened_publication_version(layer) is not None
        and has_unsynced_style(layer)
    ]


class SyncPromptAction:
    """Ask whether to sync captured items, then dispatch or discard them.

    Shared by both `ProjectCloseSyncPrompt` and `LayerRemovalSyncPrompt` so
    the dialog and its outcomes behave identically regardless of which
    trigger produced the captured items.
    """

    def __init__(
        self,
        layer_tree_menu: LayerTreeMenuProvider,
        parent=None,
    ):
        self.layer_tree_menu = layer_tree_menu
        self.parent = parent

    def prompt_to_sync_files(
        self,
        scope: list[QgsLayerTreeGroup],
        style_keys: set[SyncKey],
        data_keys: set[SyncKey],
        publication_layers: list[QgsMapLayer] | None = None,
        extra_roots: Sequence[QgsLayerTreeGroup] = (),
    ) -> None:
        """Ask whether to dispatch the existing sync actions for these files.

        ``scope`` is the part of the tree the files are read from. ``publication_layers``
        are dirty publication layers, each synced as its own style item next to the
        file styles.

        Styles are snapshotted before prompting: the layers are still alive in
        this handler, but the upload task only runs once the project has been
        cleared, by which point they are gone.
        """
        style_items = (
            self.layer_tree_menu.capture_style_items(
                scope, for_close=True, keys=style_keys, extra_roots=extra_roots
            )
            if style_keys
            else []
        )
        if publication_layers:
            style_items.extend(
                capture_publication_style_items(publication_layers, for_close=True)
            )
        data_items = (
            self.layer_tree_menu.capture_data_items(
                scope, keys=data_keys, extra_roots=extra_roots
            )
            if data_keys
            else []
        )
        changes = file_sync_changes(
            scope, style_keys | data_keys, list(publication_layers or []), extra_roots
        )
        self.prompt_and_dispatch(style_items, data_items, changes)

    def prompt_and_dispatch(
        self,
        style_items: list[StyleUploadItem],
        data_items: list[UploadableLayerItem],
        changes: SyncChanges,
    ) -> None:
        """Ask which files to sync, dispatching the checked ones.

        Unchecked style snapshots, and all of them when the user continues without
        syncing, are released so their temporary files are removed.
        """
        if not style_items and not data_items:
            discard_layer_sources(style_items)
            return
        dialog = SyncDialog(
            self.parent,
            "Unsynced changes",
            SYNC_NOW,
            CONTINUE_WITHOUT_SYNCING,
            changes,
        )
        confirmed = dialog.exec() == QDialog.DialogCode.Accepted
        message = dialog.message()
        style_to_sync, data_to_sync = select_items(
            style_items,
            data_items,
            dialog.selected(SyncKind.STYLE) if confirmed else set(),
            dialog.selected(SyncKind.DATA) if confirmed else set(),
        )
        style_task = (
            self.layer_tree_menu.dispatch_style_items(style_to_sync)
            if style_to_sync
            else None
        )
        if data_to_sync:
            upload_data = lambda: self.layer_tree_menu.dispatch_data_items(
                data_to_sync, message
            )
            if style_task is None:
                upload_data()
            else:
                # Loader connects its sync-key-releasing handlers before returning the
                # task, and Qt invokes slots in connection order, so the key is free
                # here. QgsTask emits exactly one of taskCompleted/taskTerminated, once.
                style_task.taskCompleted.connect(upload_data)
                style_task.taskTerminated.connect(upload_data)


class ProjectCloseSyncPrompt:
    """Prompt before a whole-project clear/switch/quit discards dirty changes."""

    def __init__(
        self,
        project: QgsProject,
        layer_tree_menu: LayerTreeMenuProvider,
        parent=None,
    ):
        self.project = project
        self.action = SyncPromptAction(layer_tree_menu, parent)
        # Read by LayerRemovalSyncPrompt to suppress itself: QGIS fires
        # per-layer/tree removal signals as part of its own project-clearing
        # sequence, and those would otherwise produce a second, redundant
        # prompt for layers already covered by the whole-project prompt here.
        self.is_clearing = False

    def connect(self) -> None:
        """Show a prompt before the project is cleared."""
        self.project.aboutToBeCleared.connect(self.on_project_about_to_be_cleared)
        self.project.cleared.connect(self.on_project_cleared)

    def disconnect(self) -> None:
        """Stop showing project-clear prompts."""
        self.project.aboutToBeCleared.disconnect(self.on_project_about_to_be_cleared)
        self.project.cleared.disconnect(self.on_project_cleared)

    def on_project_about_to_be_cleared(self) -> None:
        """Ask about syncing dirty file groups and dispatch existing syncs."""
        self.is_clearing = True
        root = self.project.layerTreeRoot()
        if root is None:
            return
        style_keys, data_keys = collect_dirty_file_keys([root])
        publication_layers = collect_dirty_publication_layers([root])
        if not style_keys and not data_keys and not publication_layers:
            return
        self.action.prompt_to_sync_files(
            [root], style_keys, data_keys, publication_layers
        )

    def on_project_cleared(self) -> None:
        """Clear the in-progress flag after QGIS finishes clearing the project."""
        self.is_clearing = False


class LayerRemovalSyncPrompt:
    """Prompt before an individual dirty layer/group is removed from the tree."""

    def __init__(
        self,
        project: QgsProject,
        layer_tree_menu: LayerTreeMenuProvider,
        project_close: ProjectCloseSyncPrompt,
        parent=None,
    ):
        self.project = project
        self.layer_tree_menu = layer_tree_menu
        self.action = SyncPromptAction(layer_tree_menu, parent)
        self.project_close = project_close
        self._prompted_layer_ids: set[str] = set()
        self._pending_style_items: list[StyleUploadItem] = []
        self._pending_data_items: list[UploadableLayerItem] = []
        self._pending_changes = SyncChanges()
        self._pending_layer_ids: set[str] = set()
        # Removal signals may arrive several times during one QGIS tree-removal
        # operation. Keep pre-removal IDs to clean deduplication after each
        # corresponding removedChildren notification.
        self._pending_tree_removal_ids: dict[int, list[set[str]]] = {}
        self._pending_tree_only_cleanup_ids: set[str] = set()
        # A zero-delay single-shot batches signals from the current synchronous
        # removal cascade into one prompt. Owning the timer lets disconnect()
        # cancel it and release snapshots if the plugin unloads first.
        self._flush_timer = QTimer(parent)
        self._flush_timer.setSingleShot(True)
        self._flush_timer.setInterval(0)
        self._flush_timer.timeout.connect(self._flush_pending_prompt)

    def connect(self) -> None:
        """Show prompts before dirty layers/groups are removed."""
        self.project.layersWillBeRemoved.connect(self.on_layers_will_be_removed)
        self.project.layersRemoved.connect(self.on_layers_removed)
        self.project.cleared.connect(self.on_project_cleared)
        root = self.project.layerTreeRoot()
        if root is None:
            return
        root.willRemoveChildren.connect(self.on_will_remove_children)
        root.removedChildren.connect(self.on_removed_children)

    def disconnect(self) -> None:
        """Stop showing layer-removal prompts."""
        self.project.layersWillBeRemoved.disconnect(self.on_layers_will_be_removed)
        self.project.layersRemoved.disconnect(self.on_layers_removed)
        self.project.cleared.disconnect(self.on_project_cleared)
        root = self.project.layerTreeRoot()
        if root is not None:
            root.willRemoveChildren.disconnect(self.on_will_remove_children)
            root.removedChildren.disconnect(self.on_removed_children)
        # No queued callback should prompt after unload. Captured style sources
        # own temporary snapshot directories, so release them when cancelling.
        self._flush_timer.stop()
        self.discard_pending()
        self._pending_tree_removal_ids.clear()
        self._pending_tree_only_cleanup_ids.clear()
        self._flush_timer.deleteLater()

    def on_project_cleared(self) -> None:
        """Reset removal deduplication after QGIS finishes clearing the project."""
        self._prompted_layer_ids.clear()

    def on_layers_removed(self, removed_layers: list) -> None:
        """Release layer IDs after QGIS completes their project removal."""
        self._prompted_layer_ids.difference_update(self.layer_ids(removed_layers))

    def on_layers_will_be_removed(self, removed_layers: list) -> None:
        """Prompt once for dirty file groups represented by removed layers."""
        if self.project_close.is_clearing:
            return
        layer_ids = self.layer_ids(removed_layers)
        pending_ids = set(layer_ids) - self._prompted_layer_ids
        if pending_ids:
            self.prompt_for_layer_ids(pending_ids)

    def on_will_remove_children(
        self, parent: QgsLayerTreeNode, index_from: int, index_to: int
    ) -> None:
        """Handle tree-driven layer/group removal while nodes are still attached."""
        if self.project_close.is_clearing:
            return
        project_root = self.project.layerTreeRoot()
        if project_root is None:
            return
        if isinstance(parent, QgsLayerTreeGroup) and parent is not project_root:
            # Defensive: QGIS emits willRemoveChildren while the group is still
            # attached, so this branch is normally not reached.
            if parent.parent() is None:
                removed_ids = self.layer_ids_in_subtree(parent)
                self._capture_tree_removal_ids(parent, removed_ids)
                layer_ids = removed_ids - self._prompted_layer_ids
                if layer_ids:
                    self.queue_prompt_for_layer_ids(layer_ids, scan_root=parent)
                return
        layer_ids = set()
        removed_children = parent.children()[index_from : index_to + 1]
        for child in removed_children:
            layer_ids.update(self.layer_ids_in_subtree(child))
        self._capture_tree_removal_ids(parent, layer_ids)
        pending_ids = layer_ids - self._prompted_layer_ids
        if pending_ids:
            self.queue_prompt_for_layer_ids(pending_ids, scan_root=project_root)

    def scan_roots(
        self, scan_root: QgsLayerTreeGroup | None
    ) -> tuple[QgsLayerTreeGroup, list[QgsLayerTreeGroup]] | None:
        """Return the scope to act on and the roots to search for its files.

        A removed group that is no longer in the project tree is scanned as the
        scope, and the live project tree is searched too: a dirty layer of the
        same file may have been dragged out of that group into the live tree.
        """
        project_root = self.project.layerTreeRoot()
        scope = scan_root if scan_root is not None else project_root
        if scope is None:
            return None
        if project_root is None or project_root is scope:
            return scope, [scope]
        return scope, [scope, project_root]

    def candidate_file_keys(
        self, layer_ids: set[str], roots: list[QgsLayerTreeGroup]
    ) -> set[SyncKey]:
        """Return the Rana files of the layers being removed.

        Only the removed layers are candidates. Their files are then searched in
        every root, so a dirty layer of such a file counts wherever it sits. The
        removed layers are looked up in the project registry and in the roots:
        a layer in the tree may not be registered (it is only in the tree).
        """
        layers = [
            layer
            for layer in self.project.mapLayers().values()
            if layer.id() in layer_ids
        ]
        layers += [layer for layer in unique_layers(roots) if layer.id() in layer_ids]
        return {key for layer in layers if (key := file_sync_key(layer)) is not None}

    def find_dirty_file_keys(
        self, layer_ids: set[str], roots: list[QgsLayerTreeGroup]
    ) -> tuple[set[SyncKey], set[SyncKey]]:
        """Return dirty files of the removed layers, marking their dirty layers prompted.

        A file is covered when one of the removed layers belongs to it. Its dirty
        layers are marked, wherever they sit, so they are not prompted again.
        """
        style_keys, data_keys = collect_dirty_file_keys(
            roots, self.candidate_file_keys(layer_ids, roots)
        )
        dirty_keys = style_keys | data_keys
        marked = {
            layer.id()
            for layer in unique_layers(roots)
            if file_sync_key(layer) in dirty_keys and dirty_file_kinds(layer)
        }
        self._prompted_layer_ids.update(marked)
        return style_keys, data_keys

    def find_dirty_publication_layers(
        self, layer_ids: set[str], roots: list[QgsLayerTreeGroup]
    ) -> list[QgsMapLayer]:
        """Return dirty publication layers among the given IDs, marking them prompted.

        Publication layers are synced one by one, so unlike file layers their
        siblings are not pulled in.
        """
        layers = collect_dirty_publication_layers(roots, layer_ids)
        self._prompted_layer_ids.update(layer.id() for layer in layers)
        return layers

    def prompt_for_layer_ids(
        self, layer_ids: set[str], scan_root: QgsLayerTreeGroup | None = None
    ) -> None:
        """Find and prompt once for dirty files among the specified layers."""
        resolved = self.scan_roots(scan_root)
        if resolved is None:
            return
        scope, roots = resolved
        style_keys, data_keys = self.find_dirty_file_keys(layer_ids, roots)
        publication_layers = self.find_dirty_publication_layers(layer_ids, roots)
        if not style_keys and not data_keys and not publication_layers:
            return
        self.release_prompted_in_tree(exclude=set(layer_ids))
        self.action.prompt_to_sync_files(
            [scope],
            style_keys,
            data_keys,
            publication_layers,
            extra_roots=roots[1:],
        )

    def queue_prompt_for_layer_ids(
        self, layer_ids: set[str], scan_root: QgsLayerTreeGroup | None = None
    ) -> None:
        """Capture dirty-file sync inputs now, then flush one prompt later.

        Tree-driven removal of a group tears it down bottom-up, one node at a
        time, emitting a separate ``willRemoveChildren`` for every sibling file
        group along the way. Each node is still fully live at the moment its
        own notification fires, but by the time a later sibling's notification
        arrives, earlier siblings may already be destroyed. So upload inputs
        are extracted into plain data immediately (while each group is live)
        and accumulated; only the prompt display and dispatch are deferred
        (via a zero-delay timer) until the whole removal cascade has finished
        emitting, so all affected files are covered by a single prompt.
        """
        resolved = self.scan_roots(scan_root)
        if resolved is None:
            return
        scope, roots = resolved
        extra_roots = roots[1:]
        style_keys, data_keys = self.find_dirty_file_keys(layer_ids, roots)
        publication_layers = self.find_dirty_publication_layers(layer_ids, roots)
        if not style_keys and not data_keys and not publication_layers:
            return
        if style_keys:
            self._pending_style_items.extend(
                self.layer_tree_menu.capture_style_items(
                    [scope], for_close=True, keys=style_keys, extra_roots=extra_roots
                )
            )
        if publication_layers:
            self._pending_style_items.extend(
                capture_publication_style_items(publication_layers, for_close=True)
            )
        if data_keys:
            self._pending_data_items.extend(
                self.layer_tree_menu.capture_data_items(
                    [scope], keys=data_keys, extra_roots=extra_roots
                )
            )
        self._pending_changes = self._pending_changes.merge(
            file_sync_changes(
                [scope],
                style_keys | data_keys,
                publication_layers,
                extra_roots,
            )
        )
        # Capture above while the tree/layers are still alive; defer only the
        # prompt and dispatch so notifications from this removal cascade batch.
        self._pending_layer_ids.update(layer_ids)
        if not self._flush_timer.isActive():
            self._flush_timer.start()

    def discard_pending(self) -> None:
        """Drop queued prompt inputs, releasing their captured style snapshots."""
        discard_layer_sources(self._pending_style_items)
        self._pending_style_items = []
        self._pending_data_items = []
        self._pending_changes = SyncChanges()
        self._pending_layer_ids = set()

    def release_prompted_in_tree(self, exclude: set[str] | None = None) -> None:
        """Release prompted ids that are still in the tree so they can prompt again.

        A layer still in the tree was not removed, so it must be able to prompt
        again later. ``exclude`` keeps ids whose removal is still in progress; they
        are released by ``on_layers_removed``. Ids already out of the tree are kept
        too, since their removal may still be in progress.
        """
        root = self.project.layerTreeRoot()
        if root is None:
            return
        stale_ids = {
            layer_id
            for layer_id in self._prompted_layer_ids
            if layer_id not in (exclude or set())
            and root.findLayer(layer_id) is not None
        }
        self._prompted_layer_ids.difference_update(stale_ids)

    def _flush_pending_prompt(self) -> None:
        """Show one prompt after the removal cascade has finished emitting.

        A layer-tree move (QgsLayerTreeModel drop: insert clone, then remove the
        original) also reports the original's removal. By this deferred point the
        clone is back in the tree, so queued layers still present in the tree
        were moved, not removed, and their batch is dropped without prompting.
        """
        registered_ids = set(self.project.mapLayers())
        self._prompted_layer_ids.difference_update(
            self._pending_tree_only_cleanup_ids & registered_ids
        )
        self._pending_tree_only_cleanup_ids.clear()
        self._pending_tree_removal_ids.clear()
        self.release_prompted_in_tree()
        if not self._pending_layer_ids:
            return
        root = self.project.layerTreeRoot()
        moved_ids = {
            layer_id
            for layer_id in self._pending_layer_ids
            if root is not None and root.findLayer(layer_id) is not None
        }
        if moved_ids == self._pending_layer_ids:
            self.discard_pending()
            return
        style_items = self._pending_style_items
        data_items = self._pending_data_items
        changes = self._pending_changes
        self._pending_style_items = []
        self._pending_data_items = []
        self._pending_changes = SyncChanges()
        self._pending_layer_ids = set()
        self.action.prompt_and_dispatch(style_items, data_items, changes)

    @staticmethod
    def layer_ids_in_subtree(node: QgsLayerTreeNode) -> set[str]:
        """Return layer IDs nested under a layer or group tree node."""
        if isinstance(node, QgsLayerTreeLayer):
            layer = node.layer()
            return {layer.id()} if layer is not None else set()
        if isinstance(node, QgsLayerTreeGroup):
            return {
                layer_id
                for child in node.children()
                for layer_id in LayerRemovalSyncPrompt.layer_ids_in_subtree(child)
            }
        return set()

    def on_removed_children(
        self, parent: QgsLayerTreeNode, index_from: int, index_to: int
    ) -> None:
        """Release IDs after tree-only removal if registry removal won't follow."""
        removals = self._pending_tree_removal_ids.get(id(parent))
        if not removals:
            return
        self._pending_tree_only_cleanup_ids.update(removals.pop(0))
        if not removals:
            self._pending_tree_removal_ids.pop(id(parent), None)
        if not self._flush_timer.isActive():
            self._flush_timer.start()

    def _capture_tree_removal_ids(
        self, parent: QgsLayerTreeNode, layer_ids: set[str]
    ) -> None:
        """Remember IDs before QGIS removes the corresponding tree nodes."""
        self._pending_tree_removal_ids.setdefault(id(parent), []).append(layer_ids)

    @staticmethod
    def layer_ids(removed_layers: list) -> set[str]:
        """Normalize either project removal-signal overload to layer IDs."""
        return {
            layer.id() if isinstance(layer, QgsMapLayer) else layer
            for layer in removed_layers
        }
