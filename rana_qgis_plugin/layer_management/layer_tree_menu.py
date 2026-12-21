"""Rana context-menu entries for the QGIS layer-tree panel."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from qgis.core import (
    QgsLayerTreeGroup,
    QgsLayerTreeLayer,
    QgsLayerTreeNode,
    QgsMapLayer,
    QgsRasterLayer,
    QgsVectorLayer,
)
from qgis.PyQt.QtWidgets import QAction, QDialog, QMenu

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.icons import rana_icon
from rana_qgis_plugin.layer_management.layer_manager import (
    GROUP_FILE_ID_KEY,
    GROUP_PROJECT_ID_KEY,
    GROUP_SCHEMATISATION_ID_KEY,
    RanaFileLayerRef,
    RanaPublicationLayerRef,
    is_rana_file_linked,
    layers_for_sync_keys,
    opened_publication_version,
)
from rana_qgis_plugin.layer_management.layer_sync_state import (
    LayerSyncState,
    has_unsynced_style,
    layer_sync_state,
)
from rana_qgis_plugin.layer_management.sync_changes import (
    SyncChanges,
    SyncKind,
)
from rana_qgis_plugin.layer_management.sync_lock import (
    LayerLockRegistry,
    SyncKey,
    sync_key,
)
from rana_qgis_plugin.layer_management.sync_prompt_dialog import (
    SyncDialog,
    select_items,
)
from rana_qgis_plugin.utils.data_models import (
    DataType,
    PublicationStyleTarget,
    StyleUploadItem,
    UploadableLayerItem,
)
from rana_qgis_plugin.workers.style_layers import (
    LiveLayerSource,
    capture_layer_styles,
)
from rana_qgis_plugin.workers.styling import (
    StyleUploadTask,
    discard_layer_sources,
    make_file_style_upload_item,
    make_publication_style_upload_item,
)

if TYPE_CHECKING:
    from qgis.gui import QgisInterface

_GROUP_LOADING_KEY = "rana/loading"


def capture_publication_style_items(
    layers: list[QgsMapLayer], for_close: bool = False
) -> list[StyleUploadItem]:
    """Extract publication style upload inputs for the dirty publication layers.

    One item is returned per layer with unsynced style changes. Layers without
    an opened publication version are skipped, since there is no version to
    upload to. ``for_close`` snapshots the style instead of keeping the live
    layer, as in ``capture_style_items``.
    """
    items: list[StyleUploadItem] = []
    for layer in layers:
        if not has_unsynced_style(layer):
            continue
        ref = RanaPublicationLayerRef.from_layer(layer)
        version = opened_publication_version(layer)
        if ref is None or version is None:
            continue
        if not isinstance(layer, (QgsRasterLayer, QgsVectorLayer)):
            continue
        data_type = (
            DataType.raster if isinstance(layer, QgsRasterLayer) else DataType.vector
        )
        layer_source = (
            capture_layer_styles([layer]) if for_close else LiveLayerSource([layer])
        )
        item = make_publication_style_upload_item(
            ref.publication_id,
            str(version),
            data_type,
            layer.source().split("|", 1)[0],
            f"publication {ref.publication_id} {ref.node_path}",
            ref.file_id,
            layer_source,
            layer_in_file=ref.layer_in_file,
        )
        items.append(
            replace(
                item,
                project_id=ref.project_id,
                descriptor_id=ref.descriptor_id,
                file_id=ref.file_id,
                publication=PublicationStyleTarget(
                    publication_id=ref.publication_id,
                    opened_version=version,
                    node_path=ref.node_path,
                ),
            )
        )
    return items


class LayerTreeMenuProvider:
    """Adds Rana sync actions to the layer-tree panel context menu.

    Connected to ``iface.layerTreeView().contextMenuAboutToShow``.
    File actions appear on Rana-tagged groups; publication style actions can
    target selected publication layers or groups containing them.
    """

    def __init__(
        self,
        iface: "QgisInterface",
        layer_lock_registry: LayerLockRegistry,
        error_signals: ApiErrorSignals,
        loader=None,
    ) -> None:
        self.iface = iface
        self.layer_lock_registry = layer_lock_registry
        self.loader = loader
        self.error_signals = error_signals

    def collect_sync_changes(
        self, kind: SyncKind, groups: list[QgsLayerTreeGroup]
    ) -> SyncChanges:
        """Return the changed layers per file for the one kind being synced."""
        layers = [
            layer
            for _ref, file_layers in self.file_targets(
                groups, self.identity_keys(groups)
            )
            for layer in file_layers
        ]
        return SyncChanges.from_layers(layers, {kind}, include_unknown_data=True)

    def connect(self) -> None:
        view = self.iface.layerTreeView()
        if view is not None:
            view.contextMenuAboutToShow.connect(self.on_context_menu)

    def disconnect(self) -> None:
        view = self.iface.layerTreeView()
        if view is not None:
            view.contextMenuAboutToShow.disconnect(self.on_context_menu)

    def on_context_menu(self, menu: QMenu) -> None:
        """Delegate context-menu actions to the selected node group handlers."""
        view = self.iface.layerTreeView()
        if view is None:
            return

        node = view.currentNode()
        action_getters = [
            self.get_schematisation_actions,
            self.get_file_group_actions,
            self.get_publication_style_action,
        ]
        actions = []
        for getter in action_getters:
            result = getter(menu, node)
            if result is None:
                continue
            if isinstance(result, QAction):
                actions.append(result)
            else:
                actions.extend(result)
        if actions:
            separator = QAction(menu)
            separator.setSeparator(True)
            menu.addAction(separator)
            menu.addActions(actions)

    def get_schematisation_actions(
        self, menu: QMenu, node: QgsLayerTreeNode | None
    ) -> QAction | None:
        if (
            not isinstance(node, QgsLayerTreeGroup)
            or node.customProperty(GROUP_SCHEMATISATION_ID_KEY) is None
        ):
            return None

        save_revision = QAction(rana_icon, "Save revision", menu)
        save_revision.setEnabled(
            not bool(node.customProperty(_GROUP_LOADING_KEY, False))
            and (
                self.loader is None
                or not self.loader.is_revision_upload_in_progress(
                    node.customProperty(GROUP_SCHEMATISATION_ID_KEY)
                )
            )
        )
        save_revision.triggered.connect(lambda: self.save_revision([node]))
        return save_revision

    def node_has_rana_group(self, node: QgsLayerTreeGroup | QgsLayerTreeLayer) -> bool:
        """Return whether a selected node belongs to a Rana-tagged group."""
        current = node if isinstance(node, QgsLayerTreeGroup) else node.parent()
        while isinstance(current, QgsLayerTreeGroup):
            if self._is_rana_group(current):
                return True
            current = current.parent()
        return False

    def publication_layers_for_selection(
        self, selected_nodes: list[QgsLayerTreeGroup | QgsLayerTreeLayer]
    ) -> list[QgsMapLayer]:
        """Collect publication layers selected directly or through Rana groups."""
        layers: list[QgsMapLayer] = []
        for selected_node in selected_nodes:
            if isinstance(selected_node, QgsLayerTreeGroup):
                # Groups are only sync targets when they belong to the Rana tree.
                if self._is_rana_group(selected_node):
                    layers.extend(self.collect_all_layers([selected_node]))
                continue

            layer = selected_node.layer()
            if layer is not None and self.node_has_rana_group(selected_node):
                layers.append(layer)

        unique_publication_layers: dict[str, QgsMapLayer] = {}
        for layer in layers:
            if RanaPublicationLayerRef.from_layer(layer) is not None:
                unique_publication_layers[layer.id()] = layer
        return list(unique_publication_layers.values())

    def get_publication_style_action(
        self,
        menu: QMenu,
        node: QgsLayerTreeNode | None,
    ) -> QAction | None:
        """Add the publication style action when selected Rana nodes contain layers."""
        view = self.iface.layerTreeView()
        if view is None:
            return None
        selected_nodes = [
            selected
            for selected in view.selectedNodes()
            if isinstance(selected, (QgsLayerTreeGroup, QgsLayerTreeLayer))
        ]
        if not selected_nodes and isinstance(
            node, (QgsLayerTreeGroup, QgsLayerTreeLayer)
        ):
            selected_nodes = [node]
        rana_nodes = [node for node in selected_nodes if self.node_has_rana_group(node)]
        publication_layers = self.publication_layers_for_selection(rana_nodes)
        if not publication_layers:
            return None

        label = "Sync style to Rana Publication"
        action = QAction(rana_icon, label, menu)
        dirty_layers = [
            layer for layer in publication_layers if has_unsynced_style(layer)
        ]
        publication_keys = {
            sync_key(publication_ref.project_id, publication_ref.publication_id)
            for layer in publication_layers
            if (publication_ref := RanaPublicationLayerRef.from_layer(layer))
            is not None
        }
        locked = any(
            self.layer_lock_registry.is_locked(key) for key in publication_keys
        )
        action.setEnabled(bool(dirty_layers) and not locked)
        if dirty_layers and not locked:
            action.triggered.connect(lambda: self.sync_publication_styles(dirty_layers))
        return action

    def get_file_group_actions(
        self,
        menu: QMenu,
        node: QgsLayerTreeNode | None,
    ) -> list[QAction]:
        """Add the existing file style and data actions for a Rana group."""
        if (
            not isinstance(node, QgsLayerTreeGroup)
            or node.customProperty(GROUP_SCHEMATISATION_ID_KEY) is not None
            or not self._is_rana_group(node)
        ):
            return []

        ref = self.get_group_rana_ref(node)
        if ref is None:
            return []

        locked = self.layer_lock_registry.is_locked(
            sync_key(ref.project_id, ref.file_id)
        )

        # Enablement reads the same targets as the capture that the action runs,
        # so an action is only offered when it has something to upload.
        targets = self.file_targets([node], self.identity_keys([node]))
        file_layers = [layer for _target, layers in targets for layer in layers]
        has_descriptor = any(target.descriptor_id for target, _ in targets)
        style_dirty = has_descriptor and any(
            has_unsynced_style(layer) for layer in file_layers
        )
        data_dirty = any(
            layer_sync_state(layer) is not LayerSyncState.CLEAN for layer in file_layers
        )
        sync_style = QAction(rana_icon, "Sync file style to Rana", menu)
        if locked or not style_dirty:
            sync_style.setEnabled(False)
        else:
            sync_style.triggered.connect(lambda: self.sync(SyncKind.STYLE, [node]))
        sync_data = QAction(rana_icon, "Sync file data to Rana", menu)
        if locked or not data_dirty:
            sync_data.setEnabled(False)
        else:
            sync_data.triggered.connect(lambda: self.sync(SyncKind.DATA, [node]))
        return [sync_style, sync_data]

    @staticmethod
    def layers_of_file(
        roots: list[QgsLayerTreeGroup], ref: RanaFileLayerRef
    ) -> list[QgsMapLayer]:
        """Return every layer of a Rana file under the given roots, deduplicated.

        Roots are searched in the given order, so the result is deterministic.
        A layer present in several nodes is returned once.
        """
        keys = [sync_key(ref.project_id, ref.file_id)]
        unique: dict[str, QgsMapLayer] = {}
        for root in roots:
            tree_layers = [
                layer
                for node in root.findLayers()
                if (layer := node.layer()) is not None
            ]
            for layer in layers_for_sync_keys(tree_layers, keys):
                unique.setdefault(layer.id(), layer)
        return list(unique.values())

    def capture_style_items(
        self,
        groups: list[QgsLayerTreeGroup],
        for_close: bool = False,
        keys: set[SyncKey] | None = None,
        extra_roots: Sequence[QgsLayerTreeGroup] = (),
    ) -> list[StyleUploadItem]:
        """Extract file-level style upload inputs from still-live layers.

        ``keys`` selects the files to capture; by default these are the files
        the groups themselves identify. ``for_close`` snapshots each file's
        styles to disk instead of keeping references to the live layers. Use it
        when the layers are about to be removed from the project, since the
        upload task runs after that.
        """
        items: list[StyleUploadItem] = []
        for ref, file_layers in self.file_targets(
            groups, self.identity_keys(groups) if keys is None else keys, extra_roots
        ):
            if not ref.descriptor_id:
                continue
            layer = file_layers[0]
            data_type = (
                DataType.raster
                if isinstance(layer, QgsRasterLayer)
                else DataType.vector
            )
            layer_source = (
                capture_layer_styles(file_layers)
                if for_close
                else LiveLayerSource(file_layers)
            )
            items.append(
                make_file_style_upload_item(
                    ref.descriptor_id,
                    data_type,
                    layer.source().split("|", 1)[0],
                    f"file {ref.file_id}",
                    layer_source,
                    project_id=ref.project_id,
                    file_id=ref.file_id,
                    layer_ids=frozenset(layer.id() for layer in file_layers),
                )
            )
        return items

    def dispatch_style_items(
        self, items: list[StyleUploadItem]
    ) -> StyleUploadTask | None:
        """Delegate previously-captured style upload inputs to Loader."""
        if self.loader is None:
            discard_layer_sources(items)
            return None
        publication_items = [item for item in items if item.publication is not None]
        file_items = [item for item in items if item.publication is None]
        if publication_items:
            self.loader.sync_publication_styles(publication_items)
        if not file_items:
            return None
        return self.loader.upload_styles(file_items)

    def sync(self, kind: SyncKind, groups: list[QgsLayerTreeGroup]) -> None:
        """Ask which files of one kind to sync, then dispatch the checked ones."""
        if self.loader is None:
            return
        style_items: list[StyleUploadItem] = []
        data_items: list[UploadableLayerItem] = []
        if kind is SyncKind.DATA:
            data_items = self.capture_data_items(groups)
        else:
            style_items = self.capture_style_items(groups)
        if not style_items and not data_items:
            return
        dialog = SyncDialog(
            self.iface.mainWindow(),
            f"Sync {kind.value} to Rana",
            "Continue sync",
            "Cancel sync",
            self.collect_sync_changes(kind, groups),
            show_kinds=False,
        )
        confirmed = dialog.exec() == QDialog.DialogCode.Accepted
        style_to_sync, data_to_sync = select_items(
            style_items,
            data_items,
            dialog.selected(SyncKind.STYLE) if confirmed else set(),
            dialog.selected(SyncKind.DATA) if confirmed else set(),
        )
        if style_to_sync:
            self.dispatch_style_items(style_to_sync)
        if data_to_sync:
            self.dispatch_data_items(data_to_sync, dialog.message())

    def sync_publication_styles(self, layers: list[QgsMapLayer]) -> None:
        """Prompt for dirty publication styles and dispatch only checked items."""
        if self.loader is None:
            return
        style_items = capture_publication_style_items(layers)
        if not style_items:
            return
        changes = SyncChanges.from_layers(layers, {SyncKind.STYLE})
        dialog = SyncDialog(
            self.iface.mainWindow(),
            "Sync style to Rana",
            "Continue sync",
            "Cancel sync",
            changes,
            show_kinds=False,
        )
        confirmed = dialog.exec() == QDialog.DialogCode.Accepted
        style_to_sync, _ = select_items(
            style_items,
            [],
            dialog.selected(SyncKind.STYLE) if confirmed else set(),
            set(),
        )
        if style_to_sync:
            self.dispatch_style_items(style_to_sync)

    def capture_data_items(
        self,
        groups: list[QgsLayerTreeGroup],
        keys: set[SyncKey] | None = None,
        extra_roots: Sequence[QgsLayerTreeGroup] = (),
    ) -> list[UploadableLayerItem]:
        """Extract linked-file upload inputs from still-live layers.

        ``keys`` selects the files, as in ``capture_style_items``. The source
        path comes from the file's own layer, never from a foreign layer that
        happens to sit in a group.
        """
        return [
            UploadableLayerItem(
                ref,
                Path(file_layers[0].source().split("|", 1)[0]),
                file_layers[0].name(),
                ref.project_id,
            )
            for ref, file_layers in self.file_targets(
                groups,
                self.identity_keys(groups) if keys is None else keys,
                extra_roots,
            )
        ]

    def dispatch_data_items(
        self, items: list[UploadableLayerItem], message: str | None = None
    ) -> None:
        """Delegate previously-captured linked-file uploads to Loader."""
        if self.loader is None:
            return
        self.loader.upload_existing_files(items, message)

    def save_revision(self, groups: list[QgsLayerTreeGroup]) -> None:
        """Prepare the selected schematisation revision for upload."""
        if self.loader is None or len(groups) != 1:
            return
        group = groups[0]
        self.loader.commit_opened_revision(group, self.error_signals)

    @staticmethod
    def collect_all_layers(groups: list[QgsLayerTreeGroup]) -> list[QgsMapLayer]:
        """Return every map layer under the given groups (recursive)."""
        layers: list[QgsMapLayer] = []
        for group in groups:
            for child in group.children():
                if isinstance(child, QgsLayerTreeLayer):
                    layer = child.layer()
                    if layer is not None:
                        layers.append(layer)
                elif isinstance(child, QgsLayerTreeGroup):
                    layers.extend(LayerTreeMenuProvider.collect_all_layers([child]))
        return layers

    def _is_rana_group(self, group: QgsLayerTreeGroup) -> bool:
        """Return whether a group node was created by the Rana layer opener."""
        return group.customProperty(GROUP_PROJECT_ID_KEY) is not None

    @staticmethod
    def get_group_rana_ref(group: QgsLayerTreeGroup) -> RanaFileLayerRef | None:
        """Return the Rana file a file group belongs to, or None if it has none.

        The file is the one stored on the group, so layers of other files dropped
        into the group do not change it. The descriptor and project name come from
        a layer of this file under the group when there is one. Without such a
        layer the ref has no descriptor: data uploads still work from the file id,
        but style capture skips the file.
        """
        project_id = group.customProperty(GROUP_PROJECT_ID_KEY)
        file_id = group.customProperty(GROUP_FILE_ID_KEY)
        if not isinstance(project_id, str) or not isinstance(file_id, str):
            return None
        for layer in LayerTreeMenuProvider.collect_all_layers([group]):
            ref = RanaFileLayerRef.from_layer(layer)
            if (
                ref is not None
                and is_rana_file_linked(layer)
                and ref.project_id == project_id
                and ref.file_id == file_id
            ):
                return ref
        return RanaFileLayerRef(project_id, file_id)

    @staticmethod
    def identity_keys(groups: list[QgsLayerTreeGroup]) -> set[SyncKey]:
        """Return the sync keys of the files the given groups identify."""
        keys: set[SyncKey] = set()
        for group in groups:
            ref = LayerTreeMenuProvider.get_group_rana_ref(group)
            if ref is not None:
                keys.add(sync_key(ref.project_id, ref.file_id))
        return keys

    @staticmethod
    def file_targets(
        groups: list[QgsLayerTreeGroup],
        keys: set[SyncKey],
        extra_roots: Sequence[QgsLayerTreeGroup] = (),
    ) -> list[tuple[RanaFileLayerRef, list[QgsMapLayer]]]:
        """Return each selected file once, with all of its layers.

        Files are found from the Rana layers under ``groups``, so a layer of
        another file dropped into a group is attributed to its own file.

        A file's layers are searched in the top-level roots of ``groups``
        (detached subtrees first, then the live tree), followed by
        ``extra_roots``, so a layer dragged out of a group that is being removed
        is still found in the live tree.

        Invariants: each returned list holds at least one layer of that file
        (the layer the file was found from), and ``layers[0]`` is deterministic
        because the roots and their tree order are. The returned ref comes from
        the first layer found, so its descriptor can be missing when that layer
        has none.
        """
        roots = LayerTreeMenuProvider.top_roots(groups)
        for root in extra_roots:
            if all(root is not known for known in roots):
                roots.append(root)
        targets: dict[SyncKey, tuple[RanaFileLayerRef, list[QgsMapLayer]]] = {}
        for group in groups:
            for node in group.findLayers():
                layer = node.layer()
                if layer is None or not is_rana_file_linked(layer):
                    continue
                ref = RanaFileLayerRef.from_layer(layer)
                if ref is None:
                    continue
                key = sync_key(ref.project_id, ref.file_id)
                if key not in keys or key in targets:
                    continue
                targets[key] = (
                    ref,
                    LayerTreeMenuProvider.layers_of_file(roots, ref),
                )
        return list(targets.values())

    @staticmethod
    def top_roots(groups: list[QgsLayerTreeGroup]) -> list[QgsLayerTreeGroup]:
        """Return the topmost ancestor of each group, once each, in order."""
        roots: list[QgsLayerTreeGroup] = []
        for group in groups:
            top: QgsLayerTreeNode = group
            while (parent := top.parent()) is not None:
                top = parent
            if isinstance(top, QgsLayerTreeGroup) and all(
                top is not known for known in roots
            ):
                roots.append(top)
        return roots
