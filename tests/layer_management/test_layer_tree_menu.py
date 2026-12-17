from contextlib import contextmanager
from typing import cast

from qgis.core import (
    QgsLayerTreeLayer,
    QgsLayerTreeModel,
    QgsProject,
    QgsRasterLayer,
    QgsVectorLayer,
)
from qgis.gui import QgisInterface, QgsLayerTreeView
from qgis.PyQt import sip
from qgis.PyQt.QtWidgets import QMenu

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.layer_management.layer_dirty_flags import attach_dirty_tracking
from rana_qgis_plugin.layer_management.layer_manager import (
    RanaFileLayerRef,
    RanaPublicationLayerRef,
    set_rana_refs,
)
from rana_qgis_plugin.layer_management.layer_tree_menu import LayerTreeMenuProvider
from rana_qgis_plugin.layer_management.sync_lock import LayerLockRegistry, sync_key


class FakeInterface:
    def __init__(self, view, selected_nodes=None):
        self.view = view
        self._selected_nodes = selected_nodes

    def layerTreeView(self):
        if self._selected_nodes is None:
            return self.view
        return FakeSelectionView(self.view, self._selected_nodes)


class FakeSelectionView:
    def __init__(self, view, selected_nodes):
        self.view = view
        self._selected_nodes = selected_nodes

    def selectedNodes(self):
        return self._selected_nodes

    def currentNode(self):
        return self.view.currentNode()


@contextmanager
def build_provider(
    project, group, qgis_application, registry=None, selected_nodes=None
):
    """Build a provider with a live layer-tree view, then tear the view down.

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
        cast(QgisInterface, FakeInterface(view, selected_nodes)),
        registry or LayerLockRegistry(),
        ApiErrorSignals(),
    )
    try:
        yield provider, view
    finally:
        view.setModel(None)
        sip.delete(view)
        qgis_application.processEvents()


@contextmanager
def build_menu(project, group, qgis_application, registry=None, selected_nodes=None):
    with build_provider(project, group, qgis_application, registry, selected_nodes) as (
        provider,
        _view,
    ):
        menu = QMenu()
        provider.on_context_menu(menu)
        yield menu


def actions_by_text(actions):
    return {action.text(): action for action in actions if action.text()}


def make_publication_layer(project, name, publication_id="publication"):
    layer = QgsVectorLayer("Point?crs=EPSG:4326", name, "memory")
    set_rana_refs(
        layer,
        RanaPublicationLayerRef("project", publication_id, f"{name}.gpkg", f"0:{name}"),
    )
    layer.setCustomProperty("rana/publication_version", 1)
    layer.setCustomProperty("rana/style_dirty", True)
    project.addMapLayer(layer, False)
    return layer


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
    with build_provider(project, group, qgis_application) as (provider, _view):
        menu = QMenu()
        actions = actions_by_text(provider.get_file_group_actions(menu, group))
        assert not actions["Sync style to Rana"].isEnabled()
        assert not actions["Sync data to Rana"].isEnabled()


def test_unlinked_group_has_no_context_menu_separator(qgis_application):
    project = QgsProject()
    group = project.layerTreeRoot().addGroup("unlinked")

    with build_menu(project, group, qgis_application) as menu:
        assert menu.actions() == []


def test_schematisation_getter_returns_save_revision_action(qgis_application):
    project = QgsProject()
    group = project.layerTreeRoot().addGroup("schematisation")
    group.setCustomProperty("rana/schematisation_id", "schematisation")

    with build_provider(project, group, qgis_application) as (provider, _view):
        menu = QMenu()
        action = provider.get_schematisation_actions(menu, group)

    assert action is not None
    assert action.text() == "Save revision"
    assert action.isEnabled()


def test_raster_unknown_data_keeps_group_data_sync_enabled(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    group = root.addGroup("file")
    group.setCustomProperty("rana/project_id", "project")
    raster = QgsRasterLayer("/vsimem/nonexistent.tif", "raster")
    set_rana_refs(raster, RanaFileLayerRef("project", "raster.tif"))
    project.addMapLayer(raster, False)
    group.addLayer(raster)
    with build_provider(project, group, qgis_application) as (provider, _view):
        menu = QMenu()
        actions = actions_by_text(provider.get_file_group_actions(menu, group))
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
    with build_provider(project, group, qgis_application, registry) as (
        provider,
        _view,
    ):
        menu = QMenu()
        actions = actions_by_text(provider.get_file_group_actions(menu, group))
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

    with build_provider(project, group, qgis_application) as (provider, _view):
        menu = QMenu()
        actions = actions_by_text(provider.get_file_group_actions(menu, group))
        assert actions["Sync style to Rana"].isEnabled()
        assert actions["Sync data to Rana"].isEnabled()


def test_publication_layer_node_has_style_action_only(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    publications = root.addGroup("publications")
    publication = publications.addGroup("publication")
    publication.setCustomProperty("rana/project_id", "project")
    publication.setCustomProperty("rana/publication_id", "publication")
    layer = make_publication_layer(project, "layer")
    node = publication.addLayer(layer)

    with build_provider(project, node, qgis_application, selected_nodes=[node]) as (
        provider,
        _view,
    ):
        menu = QMenu()
        action = provider.get_publication_style_action(menu, node)
        assert action is not None
        assert action.text() == "Sync style to Rana Publication"
        assert action.isEnabled()


def test_publication_group_sync_action_disables_when_locked(qgis_application):
    project = QgsProject()
    publication = project.layerTreeRoot().addGroup("publication")
    publication.setCustomProperty("rana/project_id", "project")
    publication.setCustomProperty("rana/publication_id", "publication")
    layer = make_publication_layer(project, "layer")
    publication.addLayer(layer)
    registry = LayerLockRegistry()
    registry.acquire(sync_key("project", "publication"))

    with build_provider(
        project, publication, qgis_application, registry, selected_nodes=[publication]
    ) as (provider, _view):
        menu = QMenu()
        action = provider.get_publication_style_action(menu, publication)
        assert action is not None
        assert action.text() == "Sync style to Rana Publication"
        assert not action.isEnabled()


def test_file_and_publication_styles_have_separate_context_actions(qgis_application):
    project = QgsProject()
    project_group = project.layerTreeRoot().addGroup("Project")
    project_group.setCustomProperty("rana/project_id", "project")

    file_group = project_group.addGroup("files")
    file_layer = QgsVectorLayer("Point?crs=EPSG:4326", "file", "memory")
    set_rana_refs(file_layer, RanaFileLayerRef("project", "file.gpkg"))
    file_layer.setCustomProperty("rana/style_dirty", True)
    project.addMapLayer(file_layer, False)
    file_group.addLayer(file_layer)

    publication_group = project_group.addGroup("publication")
    publication_group.setCustomProperty("rana/project_id", "project")
    publication_group.setCustomProperty("rana/publication_id", "publication")
    publication_layer = make_publication_layer(project, "publication-layer")
    publication_group.addLayer(publication_layer)

    with build_provider(
        project, project_group, qgis_application, selected_nodes=[project_group]
    ) as (provider, _view):
        menu = QMenu()
        file_actions = actions_by_text(
            provider.get_file_group_actions(menu, project_group)
        )
        publication_action = provider.get_publication_style_action(menu, project_group)
        assert file_actions["Sync style to Rana"].isEnabled()
        assert publication_action is not None
        assert publication_action.text() == "Sync style to Rana Publication"
        assert publication_action.isEnabled()

        menu = QMenu()
        provider.on_context_menu(menu)
        assert sum(action.isSeparator() for action in menu.actions()) == 1


def test_file_style_action_ignores_dirty_publication_layers(qgis_application):
    """A dirty publication layer must not enable the file style action.

    Both live under the same Rana-tagged project group, so a naive recursive
    dirty check over every layer below the node would wrongly enable "Sync
    style to Rana" even though no file style changed.
    """
    project = QgsProject()
    project_group = project.layerTreeRoot().addGroup("Project")
    project_group.setCustomProperty("rana/project_id", "project")

    file_group = project_group.addGroup("files")
    file_layer = QgsVectorLayer("Point?crs=EPSG:4326", "file", "memory")
    set_rana_refs(file_layer, RanaFileLayerRef("project", "file.gpkg"))
    project.addMapLayer(file_layer, False)
    file_group.addLayer(file_layer)

    publication_group = project_group.addGroup("publication")
    publication_group.setCustomProperty("rana/project_id", "project")
    publication_group.setCustomProperty("rana/publication_id", "publication")
    publication_layer = make_publication_layer(project, "publication-layer")
    publication_group.addLayer(publication_layer)

    with build_provider(
        project, project_group, qgis_application, selected_nodes=[project_group]
    ) as (provider, _view):
        menu = QMenu()
        file_actions = actions_by_text(
            provider.get_file_group_actions(menu, project_group)
        )
        assert not file_actions["Sync style to Rana"].isEnabled()
