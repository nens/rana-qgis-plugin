from contextlib import contextmanager
from typing import cast

from qgis.core import QgsLayerTreeModel, QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.gui import QgisInterface, QgsLayerTreeView
from qgis.PyQt import sip
from qgis.PyQt.QtWidgets import QMenu

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.layer_management.layer_dirty_flags import attach_dirty_tracking
from rana_qgis_plugin.layer_management.layer_manager import (
    RanaFileLayerRef,
    set_rana_refs,
)
from rana_qgis_plugin.layer_management.layer_tree_menu import LayerTreeMenuProvider
from rana_qgis_plugin.layer_management.sync_lock import LayerLockRegistry, sync_key


class FakeInterface:
    def __init__(self, view):
        self.view = view

    def layerTreeView(self):
        return self.view


@contextmanager
def build_menu(project, group, qgis_application, registry=None):
    """Build the Rana context menu for `group` and tear the view down again.

    The view schedules its own layout work on a Qt timer, so it has to be
    destroyed (and its queued events flushed) while the project's layer tree
    is still alive. Letting it outlive the project crashes QGIS once the timer
    fires against freed tree nodes.
    """
    view = QgsLayerTreeView()
    model = QgsLayerTreeModel(project.layerTreeRoot(), view)
    view.setModel(model)
    view.setCurrentNode(group)
    menu = QMenu()
    provider = LayerTreeMenuProvider(
        cast(QgisInterface, FakeInterface(view)),
        registry or LayerLockRegistry(),
        ApiErrorSignals(),
    )
    provider.on_context_menu(menu)
    try:
        yield menu
    finally:
        view.setModel(None)
        sip.delete(view)
        qgis_application.processEvents()


def test_unlinked_dirty_layer_does_not_enable_group_sync(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    group = root.addGroup("file")
    group.setCustomProperty("rana/project_id", "project")
    linked = QgsVectorLayer("Point?crs=EPSG:4326", "linked", "memory")
    set_rana_refs(linked, RanaFileLayerRef("project", "file.gpkg"))
    project.addMapLayer(linked, False)
    group.addLayer(linked)
    unlinked = QgsVectorLayer("Point?crs=EPSG:4326", "unlinked", "memory")
    unlinked.setCustomProperty("rana/style_dirty", True)
    unlinked.setCustomProperty("rana/data_sync_state", "dirty")
    project.addMapLayer(unlinked, False)
    group.addLayer(unlinked)
    with build_menu(project, group, qgis_application) as menu:
        actions = {action.text(): action for action in menu.actions() if action.text()}
        assert not actions["Sync style to Rana"].isEnabled()
        assert not actions["Sync data to Rana"].isEnabled()


def test_raster_unknown_data_keeps_group_data_sync_enabled(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    group = root.addGroup("file")
    group.setCustomProperty("rana/project_id", "project")
    raster = QgsRasterLayer("/vsimem/nonexistent.tif", "raster")
    set_rana_refs(raster, RanaFileLayerRef("project", "raster.tif"))
    project.addMapLayer(raster, False)
    group.addLayer(raster)
    with build_menu(project, group, qgis_application) as menu:
        actions = {action.text(): action for action in menu.actions() if action.text()}
        assert not actions["Sync style to Rana"].isEnabled()
        assert actions["Sync data to Rana"].isEnabled()


def test_locked_file_disables_data_sync(qgis_application):
    project = QgsProject()
    group = project.layerTreeRoot().addGroup("file")
    group.setCustomProperty("rana/project_id", "project")
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "layer", "memory")
    set_rana_refs(layer, RanaFileLayerRef("project", "file.gpkg", descriptor_id="desc"))
    layer.setCustomProperty("rana/data_sync_state", "dirty")
    project.addMapLayer(layer, False)
    group.addLayer(layer)
    registry = LayerLockRegistry()
    registry.acquire(sync_key("project", "file.gpkg"))
    with build_menu(project, group, qgis_application, registry) as menu:
        actions = {action.text(): action for action in menu.actions() if action.text()}
        assert not actions["Sync data to Rana"].isEnabled()


def test_dirty_linked_layer_enables_data_and_style_sync(qgis_application):
    project = QgsProject()
    group = project.layerTreeRoot().addGroup("file")
    group.setCustomProperty("rana/project_id", "project")
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "layer", "memory")
    set_rana_refs(layer, RanaFileLayerRef("project", "file.gpkg"))
    attach_dirty_tracking(layer)
    project.addMapLayer(layer, False)
    group.addLayer(layer)

    layer.startEditing()
    layer.commitChanges()
    layer.styleChanged.emit()

    with build_menu(project, group, qgis_application) as menu:
        actions = {action.text(): action for action in menu.actions() if action.text()}
        assert actions["Sync style to Rana"].isEnabled()
        assert actions["Sync data to Rana"].isEnabled()
