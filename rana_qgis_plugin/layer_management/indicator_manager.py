"""Show dirty-state and upload-lock indicators on layer tree items."""

from collections.abc import Callable
from enum import Enum

from qgis.core import (
    QgsApplication,
    QgsLayerTreeGroup,
    QgsLayerTreeLayer,
    QgsLayerTreeNode,
    QgsMapLayer,
    QgsProject,
)
from qgis.gui import QgsLayerTreeView, QgsLayerTreeViewIndicator

from rana_qgis_plugin.layer_management.layer_dirty_flags import (
    DATA_SYNC_STATE_PROPERTY,
    STYLE_DIRTY_PROPERTY,
)
from rana_qgis_plugin.layer_management.layer_manager import RanaFileLayerRef
from rana_qgis_plugin.layer_management.layer_sync_state import should_badge
from rana_qgis_plugin.layer_management.upload_lock import UPLOAD_LOCK_PROPERTY


class IndicatorKind(Enum):
    """The kinds of indicator this manager can attach to a layer tree node."""

    DIRTY = "dirty"
    UPLOAD = "upload"


_INDICATOR_STYLES = {
    IndicatorKind.DIRTY: ("/mIconWarning.svg", "Has unsynced changes to Rana"),
    IndicatorKind.UPLOAD: (
        "/locked.svg",
        "Uploading to Rana \u2014 read-only until the upload finishes",
    ),
}
_TRACKED_PROPERTY_KEYS = {
    UPLOAD_LOCK_PROPERTY,
    DATA_SYNC_STATE_PROPERTY,
    STYLE_DIRTY_PROPERTY,
    *RanaFileLayerRef.PROPERTY_KEYS.values(),
}


class IndicatorManager:
    """Attach an indicator to Rana-linked layers when they become dirty."""

    def __init__(self, project: QgsProject, layer_tree_view: QgsLayerTreeView):
        self.project = project
        self.layer_tree_view = layer_tree_view
        self._tracked_layers: dict[str, tuple[QgsMapLayer, Callable[[str], None]]] = {}
        self._indicators: dict[
            tuple[QgsLayerTreeNode, IndicatorKind], QgsLayerTreeViewIndicator
        ] = {}

    def connect(self) -> None:
        """Start tracking layers added to the project."""
        self.project.layersAdded.connect(self.track_layers)
        self.project.layersWillBeRemoved.connect(self.on_layers_will_be_removed)
        root = self.project.layerTreeRoot()
        if root is None:
            return
        root.willRemoveChildren.connect(self.on_will_remove_children)
        root.addedChildren.connect(self.on_added_children)
        root.removedChildren.connect(self.on_removed_children)

    def disconnect(self) -> None:
        """Stop tracking project and layer signals."""
        self.project.layersAdded.disconnect(self.track_layers)
        self.project.layersWillBeRemoved.disconnect(self.on_layers_will_be_removed)
        root = self.project.layerTreeRoot()
        if root is not None:
            root.willRemoveChildren.disconnect(self.on_will_remove_children)
            root.addedChildren.disconnect(self.on_added_children)
            root.removedChildren.disconnect(self.on_removed_children)
        for layer, property_slot in self._tracked_layers.values():
            layer.customPropertyChanged.disconnect(property_slot)
        self._tracked_layers.clear()
        root = self.project.layerTreeRoot()
        if root is None:
            return
        self.remove_subtree_indicators(root)

    def track_layers(self, layers: list[QgsMapLayer]) -> None:
        """Watch dirty-state and Rana-reference properties on new layers."""
        for layer in layers:
            if layer.id() in self._tracked_layers:
                continue
            property_slot = lambda key, target=layer: self.on_custom_property_changed(
                target, key
            )
            layer.customPropertyChanged.connect(property_slot)
            self._tracked_layers[layer.id()] = (layer, property_slot)

    def on_layers_will_be_removed(self, layer_ids: list[str]) -> None:
        """Stop watching layers as they leave the project registry."""
        for layer_id in layer_ids:
            tracked = self._tracked_layers.pop(layer_id, None)
            if tracked is not None:
                tracked[0].customPropertyChanged.disconnect(tracked[1])

    def on_custom_property_changed(self, layer: QgsMapLayer, key: str) -> None:
        """Refresh the layer badge when dirty state or Rana linkage changes."""
        if key in _TRACKED_PROPERTY_KEYS:
            self.update_layer(layer)

    def on_added_children(
        self, parent: QgsLayerTreeNode, index_from: int, index_to: int
    ) -> None:
        """Refresh tracked layers when their layer-tree nodes are attached."""
        layer_nodes: list[QgsLayerTreeLayer] = []
        for child in parent.children()[index_from : index_to + 1]:
            if isinstance(child, QgsLayerTreeLayer):
                layer_nodes.append(child)
            elif isinstance(child, QgsLayerTreeGroup):
                layer_nodes.extend(self.descendant_layers(child))
        ancestors: set[QgsLayerTreeGroup] = set()
        for layer_node in layer_nodes:
            layer = layer_node.layer()
            if layer is None or layer.id() not in self._tracked_layers:
                continue
            self.set_layer_indicators(layer_node, layer)
            ancestors.update(self.ancestor_groups(layer_node))
        for group in ancestors:
            self.update_group(group)

    def update_layer(self, layer: QgsMapLayer) -> None:
        """Refresh the indicators of every tree node holding this layer."""
        root = self.project.layerTreeRoot()
        if root is None:
            return
        for node in root.findLayers():
            if node.layerId() == layer.id():
                self.update_layer_node(node, layer)

    def update_layer_node(self, node: QgsLayerTreeLayer, layer: QgsMapLayer) -> None:
        """Refresh one layer node's indicators and its ancestor group indicators."""
        self.set_layer_indicators(node, layer)
        for group in self.ancestor_groups(node):
            self.update_group(group)

    def set_layer_indicators(self, node: QgsLayerTreeLayer, layer: QgsMapLayer) -> None:
        """Set the dirty and upload-lock indicators on one layer node."""
        is_dirty = should_badge(layer)
        self.set_indicator(node, IndicatorKind.DIRTY, is_dirty)
        # Not tied to Rana linking: any layer on the uploading file is locked.
        is_locked = layer.customProperty(UPLOAD_LOCK_PROPERTY) is not None
        self.set_indicator(node, IndicatorKind.UPLOAD, is_locked)

    @staticmethod
    def ancestor_groups(node: QgsLayerTreeNode) -> list[QgsLayerTreeGroup]:
        """Return the groups above a tree node, nearest first."""
        groups: list[QgsLayerTreeGroup] = []
        parent = node.parent()
        while isinstance(parent, QgsLayerTreeGroup):
            groups.append(parent)
            parent = parent.parent()
        return groups

    def update_group(self, group: QgsLayerTreeGroup) -> None:
        """Set a group indicator if any linked descendant layer is dirty."""
        is_dirty = False
        for layer_node in self.descendant_layers(group):
            layer = layer_node.layer()
            if layer is not None and should_badge(layer):
                is_dirty = True
                break
        self.set_indicator(group, IndicatorKind.DIRTY, is_dirty)

    @staticmethod
    def descendant_layers(group: QgsLayerTreeGroup) -> list[QgsLayerTreeLayer]:
        """Return all layer nodes nested under a group."""
        layer_nodes = []
        for child in group.children():
            if isinstance(child, QgsLayerTreeLayer):
                layer_nodes.append(child)
            elif isinstance(child, QgsLayerTreeGroup):
                layer_nodes.extend(IndicatorManager.descendant_layers(child))
        return layer_nodes

    def set_indicator(
        self, node: QgsLayerTreeNode, kind: IndicatorKind, show: bool
    ) -> None:
        """Attach or detach one kind of managed indicator on a tree node."""
        indicator = self.managed_indicator(node, kind)
        if show and indicator is None:
            icon, tooltip = _INDICATOR_STYLES[kind]
            indicator = QgsLayerTreeViewIndicator(self.layer_tree_view)
            indicator.setIcon(QgsApplication.getThemeIcon(icon))
            indicator.setToolTip(tooltip)
            self.layer_tree_view.addIndicator(node, indicator)
            self._indicators[(node, kind)] = indicator
        elif not show and indicator is not None:
            self.detach_indicator(node, kind)

    def detach_indicator(self, node: QgsLayerTreeNode, kind: IndicatorKind) -> None:
        """Remove one managed indicator from its node and forget it."""
        indicator = self._indicators.pop((node, kind), None)
        if indicator is None:
            return
        self.layer_tree_view.removeIndicator(node, indicator)
        indicator.deleteLater()

    def managed_indicator(
        self, node: QgsLayerTreeNode, kind: IndicatorKind
    ) -> QgsLayerTreeViewIndicator | None:
        """Return this manager's indicator of one kind on a node, if attached."""
        return self._indicators.get((node, kind))

    def on_will_remove_children(
        self, parent: QgsLayerTreeNode, index_from: int, index_to: int
    ) -> None:
        """Remove indicators from a subtree before QGIS deletes its nodes."""
        if not isinstance(parent, QgsLayerTreeGroup):
            return
        for child in parent.children()[index_from : index_to + 1]:
            self.remove_subtree_indicators(child)

    def on_removed_children(
        self, parent: QgsLayerTreeNode, _index_from: int, _index_to: int
    ) -> None:
        """Refresh surviving groups after their children have been removed."""
        if isinstance(parent, QgsLayerTreeGroup):
            self.update_group(parent)
            ancestor = parent.parent()
            while isinstance(ancestor, QgsLayerTreeGroup):
                self.update_group(ancestor)
                ancestor = ancestor.parent()

    def remove_subtree_indicators(self, node: QgsLayerTreeNode) -> None:
        """Detach indicators owned by this manager from a removed subtree."""
        for kind in IndicatorKind:
            self.detach_indicator(node, kind)
        if isinstance(node, QgsLayerTreeGroup):
            for child in node.children():
                self.remove_subtree_indicators(child)
