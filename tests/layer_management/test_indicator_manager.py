from qgis.core import (
    QgsLayerTreeGroup,
    QgsLayerTreeModel,
    QgsLayerTreeNode,
    QgsProject,
    QgsVectorLayer,
)
from qgis.gui import QgsLayerTreeView

from rana_qgis_plugin.layer_management.indicator_manager import IndicatorManager
from rana_qgis_plugin.layer_management.layer_dirty_flags import (
    attach_dirty_tracking,
    clear_dirty,
)
from rana_qgis_plugin.layer_management.layer_manager import (
    RanaFileLayerRef,
    clear_rana_file_ref,
    set_rana_refs,
)
from rana_qgis_plugin.layer_management.upload_lock import UPLOAD_LOCK_PROPERTY


def make_linked_vector_layer(name: str) -> QgsVectorLayer:
    layer = QgsVectorLayer("Point?crs=EPSG:4326", name, "memory")
    set_rana_refs(layer, RanaFileLayerRef("project", f"{name}.gpkg"))
    attach_dirty_tracking(layer)
    return layer


def make_vector_layer(name: str) -> QgsVectorLayer:
    layer = QgsVectorLayer("Point?crs=EPSG:4326", name, "memory")
    attach_dirty_tracking(layer)
    return layer


def make_indicator_manager(project: QgsProject):
    view = QgsLayerTreeView()
    model = QgsLayerTreeModel(project.layerTreeRoot(), view)
    view.setModel(model)
    manager = IndicatorManager(project, view)
    manager.connect()
    return view, manager


def test_layer_indicator_added_after_dirty_property_changes(qgis_application):
    project = QgsProject.instance()
    project.clear()
    view, manager = make_indicator_manager(project)

    layer = make_linked_vector_layer("linked")
    project.addMapLayer(layer, False)
    node = project.layerTreeRoot().addLayer(layer)

    layer.styleChanged.emit()

    indicators = view.indicators(node)
    assert len(indicators) == 1
    assert indicators[0].toolTip() == "Has unsynced changes to Rana"

    manager.disconnect()
    view.removeIndicator(node, indicators[0])
    indicators[0].deleteLater()
    project.clear()


def test_layer_indicator_removed_after_dirty_property_is_cleared(qgis_application):
    project = QgsProject.instance()
    project.clear()
    view, manager = make_indicator_manager(project)

    layer = make_linked_vector_layer("linked")
    project.addMapLayer(layer, False)
    node = project.layerTreeRoot().addLayer(layer)
    layer.startEditing()
    assert layer.commitChanges()

    indicators = view.indicators(node)
    assert len(indicators) == 1
    clear_dirty(layer, "rana/data_sync_state")
    assert view.indicators(node) == []

    manager.disconnect()
    project.clear()


def test_non_rana_layer_does_not_receive_indicator(qgis_application):
    project = QgsProject.instance()
    project.clear()
    view, manager = make_indicator_manager(project)

    layer = QgsVectorLayer("Point?crs=EPSG:4326", "unlinked", "memory")
    attach_dirty_tracking(layer)
    project.addMapLayer(layer, False)
    root = project.layerTreeRoot()
    assert root is not None
    node = root.addLayer(layer)
    layer.styleChanged.emit()

    assert view.indicators(node) == []

    manager.disconnect()
    project.clear()


def test_layer_linked_after_add_updates_layer_and_ancestor_indicators(
    qgis_application,
):
    """Linking an already-tracked dirty layer adds its badge and unlinking
    removes it, while ancestors retain badges for other dirty descendants.
    """
    project = QgsProject.instance()
    project.clear()
    view, manager = make_indicator_manager(project)
    root = project.layerTreeRoot()
    group = root.addGroup("files")
    other_layer = make_linked_vector_layer("other-dirty")
    other_layer.setCustomProperty("rana/style_dirty", True)
    project.addMapLayer(other_layer, False)
    other_node = group.addLayer(other_layer)
    layer = make_vector_layer("linked-later")
    layer.setCustomProperty("rana/data_sync_state", "dirty")
    project.addMapLayer(layer, False)
    node = group.addLayer(layer)

    assert len(view.indicators(other_node)) == 1
    assert len(view.indicators(group)) == 1
    set_rana_refs(layer, RanaFileLayerRef("project", "linked-later.gpkg"))

    assert len(view.indicators(node)) == 1
    assert len(view.indicators(group)) == 1
    assert len(view.indicators(root)) == 1

    clear_rana_file_ref(layer)
    assert layer.customProperty("rana/data_sync_state") is None
    assert view.indicators(node) == []
    assert len(view.indicators(other_node)) == 1
    assert len(view.indicators(group)) == 1

    clear_dirty(other_layer, "rana/style_dirty")
    assert view.indicators(other_node) == []
    assert view.indicators(group) == []
    assert view.indicators(root) == []

    manager.disconnect()
    project.clear()


def test_tracking_initially_refreshes_already_dirty_added_layer(qgis_application):
    """An already-dirty layer gets layer and group badges when its node is added."""
    project = QgsProject.instance()
    project.clear()
    view, manager = make_indicator_manager(project)
    root = project.layerTreeRoot()
    group = root.addGroup("files")
    layer = make_linked_vector_layer("already-dirty")
    layer.setCustomProperty("rana/style_dirty", True)

    project.addMapLayer(layer, False)
    node = group.addLayer(layer)

    assert len(view.indicators(node)) == 1
    assert len(view.indicators(group)) == 1

    manager.disconnect()
    project.clear()


def test_removing_unlinked_tracked_layer_disconnects_its_property_slot(
    qgis_application,
):
    """Removing a tracked but unlinked layer also releases its signal slot."""
    project = QgsProject.instance()
    project.clear()
    _, manager = make_indicator_manager(project)
    layer = make_vector_layer("unlinked")
    layer_id = layer.id()
    project.addMapLayer(layer)

    assert layer_id in manager._tracked_layers

    project.removeMapLayer(layer_id)

    assert layer_id not in manager._tracked_layers
    manager.disconnect()
    project.clear()


def test_group_indicator_remains_until_all_dirty_children_are_clean(qgis_application):
    project = QgsProject.instance()
    project.clear()
    view, manager = make_indicator_manager(project)
    root = project.layerTreeRoot()
    group = root.addGroup("files")
    first_layer = make_linked_vector_layer("first")
    second_layer = make_linked_vector_layer("second")
    project.addMapLayer(first_layer, False)
    project.addMapLayer(second_layer, False)
    first_node = group.addLayer(first_layer)
    second_node = group.addLayer(second_layer)

    first_layer.styleChanged.emit()
    second_layer.styleChanged.emit()
    assert len(view.indicators(first_node)) == 1
    assert len(view.indicators(second_node)) == 1
    assert len(view.indicators(group)) == 1
    assert len(view.indicators(root)) == 1

    clear_dirty(first_layer, "rana/style_dirty")
    assert len(view.indicators(group)) == 1
    assert len(view.indicators(root)) == 1

    clear_dirty(second_layer, "rana/style_dirty")
    assert view.indicators(first_node) == []
    assert view.indicators(second_node) == []
    assert view.indicators(group) == []
    assert view.indicators(root) == []

    manager.disconnect()
    project.clear()


def test_tree_removed_layer_stays_tracked_and_updates_after_reinsert(qgis_application):
    project = QgsProject.instance()
    project.clear()
    view, manager = make_indicator_manager(project)
    root = project.layerTreeRoot()
    group = root.addGroup("files")
    layer = make_linked_vector_layer("linked")
    layer_id = layer.id()
    project.addMapLayer(layer, False)
    node = group.addLayer(layer)
    layer.styleChanged.emit()
    assert len(view.indicators(node)) == 1
    assert len(view.indicators(group)) == 1

    group.removeChildNode(node)

    assert view.indicators(group) == []
    assert layer.id() in manager._tracked_layers

    moved_node = root.addLayer(layer)
    layer.styleChanged.emit()

    assert len(view.indicators(moved_node)) == 1
    assert layer.id() in manager._tracked_layers

    manager.disconnect()
    project.clear()


def test_removed_layer_detaches_layer_and_group_indicators(qgis_application):
    project = QgsProject.instance()
    project.clear()
    view, manager = make_indicator_manager(project)
    root = project.layerTreeRoot()
    group = root.addGroup("files")
    layer = make_linked_vector_layer("linked")
    layer_id = layer.id()
    project.addMapLayer(layer, False)
    node = group.addLayer(layer)
    layer.styleChanged.emit()
    assert len(view.indicators(node)) == 1
    assert len(view.indicators(group)) == 1

    project.removeMapLayer(layer.id())

    assert layer_id not in manager._tracked_layers
    assert view.indicators(group) == []
    manager.disconnect()
    project.clear()


def test_disconnect_removes_managed_indicators(qgis_application):
    project = QgsProject.instance()
    project.clear()
    view, manager = make_indicator_manager(project)
    layer = make_linked_vector_layer("linked")
    project.addMapLayer(layer, False)
    group = project.layerTreeRoot().addGroup("files")
    node = group.addLayer(layer)
    layer.styleChanged.emit()
    assert len(view.indicators(node)) == 1
    assert len(view.indicators(group)) == 1

    manager.disconnect()

    assert view.indicators(node) == []
    assert view.indicators(group) == []
    layer.styleChanged.emit()
    assert view.indicators(node) == []
    project.clear()


def test_upload_lock_indicator_follows_the_lock_property(qgis_application):
    project = QgsProject.instance()
    project.clear()
    view, manager = make_indicator_manager(project)
    group = project.layerTreeRoot().addGroup("files")
    layer = make_vector_layer("unlinked")
    project.addMapLayer(layer, False)
    node = group.addLayer(layer)

    layer.setCustomProperty(UPLOAD_LOCK_PROPERTY, "false")

    assert [i.toolTip() for i in view.indicators(node)] == [
        "Uploading to Rana \u2014 read-only until the upload finishes"
    ]
    assert view.indicators(group) == []

    layer.removeCustomProperty(UPLOAD_LOCK_PROPERTY)

    assert view.indicators(node) == []
    manager.disconnect()
    project.clear()


def test_dirty_and_upload_indicators_coexist(qgis_application):
    project = QgsProject.instance()
    project.clear()
    view, manager = make_indicator_manager(project)
    layer = make_linked_vector_layer("linked")
    project.addMapLayer(layer, False)
    node = project.layerTreeRoot().addLayer(layer)
    layer.styleChanged.emit()

    layer.setCustomProperty(UPLOAD_LOCK_PROPERTY, "false")

    assert len(view.indicators(node)) == 2

    layer.removeCustomProperty(UPLOAD_LOCK_PROPERTY)

    assert [i.toolTip() for i in view.indicators(node)] == [
        "Has unsynced changes to Rana"
    ]
    manager.disconnect()
    assert view.indicators(node) == []
    project.clear()


def move_node(
    node: QgsLayerTreeNode,
    target: QgsLayerTreeGroup,
    index: int,
) -> QgsLayerTreeNode:
    """Mimic QgsLayerTreeModel drop: insert a clone, then remove the original."""
    clone = node.clone()
    target.insertChildNode(index, clone)
    node.parent().removeChildNode(node)
    return clone


def test_moved_dirty_layer_node_keeps_indicator_when_moved_to_other_group(
    qgis_application,
):
    project = QgsProject.instance()
    project.clear()
    root = project.layerTreeRoot()
    view, manager = make_indicator_manager(project)
    try:
        layer = make_linked_vector_layer("dirty")
        project.addMapLayer(layer, False)
        source = root.addGroup("source")
        target = root.addGroup("target")
        node = source.addLayer(layer)
        layer.setCustomProperty("rana/data_sync_state", "dirty")

        clone = move_node(node, target, 0)

        assert len(view.indicators(clone)) == 1
    finally:
        manager.disconnect()
        project.clear()


def test_moved_dirty_layer_node_keeps_indicator_when_moved_within_group(
    qgis_application,
):
    project = QgsProject.instance()
    project.clear()
    root = project.layerTreeRoot()
    view, manager = make_indicator_manager(project)
    try:
        layer = make_linked_vector_layer("dirty")
        project.addMapLayer(layer, False)
        source = root.addGroup("source")
        node = source.addLayer(layer)
        layer.setCustomProperty("rana/data_sync_state", "dirty")

        clone = move_node(node, source, 1)

        assert len(view.indicators(clone)) == 1
    finally:
        manager.disconnect()
        project.clear()


def test_moved_group_with_dirty_layer_keeps_indicators(qgis_application):
    project = QgsProject.instance()
    project.clear()
    root = project.layerTreeRoot()
    view, manager = make_indicator_manager(project)
    try:
        layer = make_linked_vector_layer("dirty")
        project.addMapLayer(layer, False)
        source = root.addGroup("source")
        target = root.addGroup("target")
        moved_group = source.addGroup("moved")
        moved_group.addLayer(layer)
        layer.setCustomProperty("rana/data_sync_state", "dirty")

        clone_group = move_node(moved_group, target, 0)

        assert len(view.indicators(clone_group.findLayer(layer.id()))) == 1
        assert len(view.indicators(clone_group)) == 1
    finally:
        manager.disconnect()
        project.clear()
