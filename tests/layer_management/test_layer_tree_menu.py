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
from rana_qgis_plugin.layer_management.layer_dirty_flags import (
    STYLE_DIRTY_PROPERTY,
    attach_dirty_tracking,
)
from rana_qgis_plugin.layer_management.layer_manager import (
    GROUP_FILE_ID_KEY,
    RanaFileLayerRef,
    RanaPublicationLayerRef,
    set_rana_refs,
)
from rana_qgis_plugin.layer_management.layer_sync_state import has_unsynced_style
from rana_qgis_plugin.layer_management.layer_tree_menu import LayerTreeMenuProvider
from rana_qgis_plugin.layer_management.sync_lock import LayerLockRegistry, sync_key
from rana_qgis_plugin.loader import Loader
from rana_qgis_plugin.workers.styling import StyleUploadTask
from tests.layer_management.sync_prompt_helpers import add_file_group
from tests.loader.helpers import make_loader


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
    group.setCustomProperty(GROUP_FILE_ID_KEY, "file.gpkg")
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
        assert not actions["Sync file style to Rana"].isEnabled()
        assert not actions["Sync file data to Rana"].isEnabled()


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
    group.setCustomProperty(GROUP_FILE_ID_KEY, "raster.tif")
    raster = QgsRasterLayer("/vsimem/nonexistent.tif", "raster")
    set_rana_refs(raster, RanaFileLayerRef("project", "raster.tif"))
    project.addMapLayer(raster, False)
    group.addLayer(raster)
    with build_provider(project, group, qgis_application) as (provider, _view):
        menu = QMenu()
        actions = actions_by_text(provider.get_file_group_actions(menu, group))
        assert not actions["Sync file style to Rana"].isEnabled()
        assert actions["Sync file data to Rana"].isEnabled()


def test_locked_file_disables_data_sync(qgis_application):
    project = QgsProject()
    group = project.layerTreeRoot().addGroup("file")
    group.setCustomProperty("rana/project_id", "project")
    group.setCustomProperty(GROUP_FILE_ID_KEY, "file.gpkg")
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
        assert not actions["Sync file data to Rana"].isEnabled()


def test_dirty_linked_layer_enables_data_and_style_sync(qgis_application):
    project = QgsProject()
    group = project.layerTreeRoot().addGroup("file")
    group.setCustomProperty("rana/project_id", "project")
    group.setCustomProperty(GROUP_FILE_ID_KEY, "file.gpkg")
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "layer", "memory")
    set_rana_refs(layer, RanaFileLayerRef("project", "file.gpkg", "desc"))
    attach_dirty_tracking(layer)
    project.addMapLayer(layer, False)
    group.addLayer(layer)

    layer.startEditing()
    layer.commitChanges()
    layer.styleChanged.emit()

    with build_provider(project, group, qgis_application) as (provider, _view):
        menu = QMenu()
        actions = actions_by_text(provider.get_file_group_actions(menu, group))
        assert actions["Sync file style to Rana"].isEnabled()
        assert actions["Sync file data to Rana"].isEnabled()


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
    file_group.setCustomProperty("rana/project_id", "project")
    file_group.setCustomProperty(GROUP_FILE_ID_KEY, "file.gpkg")
    file_layer = QgsVectorLayer("Point?crs=EPSG:4326", "file", "memory")
    set_rana_refs(file_layer, RanaFileLayerRef("project", "file.gpkg", "desc"))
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
            provider.get_file_group_actions(menu, file_group)
        )
        publication_action = provider.get_publication_style_action(menu, project_group)
        assert file_actions["Sync file style to Rana"].isEnabled()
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
    file_group.setCustomProperty("rana/project_id", "project")
    file_group.setCustomProperty(GROUP_FILE_ID_KEY, "file.gpkg")
    file_layer = QgsVectorLayer("Point?crs=EPSG:4326", "file", "memory")
    set_rana_refs(file_layer, RanaFileLayerRef("project", "file.gpkg", "desc"))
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
            provider.get_file_group_actions(menu, file_group)
        )
        assert not file_actions["Sync file style to Rana"].isEnabled()


def add_file_layer(project, name, file_id, descriptor_id="desc", dirty_style=False):
    layer = QgsVectorLayer("Point?crs=EPSG:4326", name, "memory")
    set_rana_refs(layer, RanaFileLayerRef("project", file_id, descriptor_id))
    attach_dirty_tracking(layer)
    project.addMapLayer(layer, False)
    if dirty_style:
        layer.styleChanged.emit()
    return layer


def make_file_group_with_moved_dirty_style_layer(project, root, qgis_application):
    """Return a file group whose dirty-style layer was dragged out to a plain group."""
    group = root.addGroup("file")
    group.setCustomProperty("rana/project_id", "project")
    group.setCustomProperty(GROUP_FILE_ID_KEY, "file.gpkg")
    sibling = add_file_layer(project, "sibling", "file.gpkg")
    group.addLayer(sibling)
    dirty = add_file_layer(project, "dirty", "file.gpkg", dirty_style=True)
    group.addLayer(dirty)
    elsewhere = root.addGroup("elsewhere")
    node = group.findLayer(dirty.id())
    elsewhere.insertChildNode(0, node.clone())
    group.removeChildNode(node)
    return group, sibling, dirty


def test_style_capture_includes_dirty_layer_moved_out_of_file_group(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    group, sibling, dirty = make_file_group_with_moved_dirty_style_layer(
        project, root, qgis_application
    )

    with build_provider(project, group, qgis_application) as (provider, _view):
        items = provider.capture_style_items([group])

    assert len(items) == 1
    captured = items[0].layer_source.layers
    assert dirty in captured
    assert sibling in captured


def test_moved_out_dirty_style_is_cleared_for_file_after_sync(qgis_application):
    project = QgsProject.instance()
    project.clear()
    root = project.layerTreeRoot()
    try:
        _group, _sibling, dirty = make_file_group_with_moved_dirty_style_layer(
            project, root, qgis_application
        )

        assert dirty in Loader.layers_for_keys([sync_key("project", "file.gpkg")])
    finally:
        project.clear()


def test_style_action_enabled_when_only_dirty_style_is_on_moved_out_layer(
    qgis_application,
):
    project = QgsProject()
    root = project.layerTreeRoot()
    group, _sibling, _dirty = make_file_group_with_moved_dirty_style_layer(
        project, root, qgis_application
    )

    with build_provider(project, group, qgis_application) as (provider, _view):
        menu = QMenu()
        actions = actions_by_text(provider.get_file_group_actions(menu, group))
        assert actions["Sync file style to Rana"].isEnabled()


def test_style_capture_excludes_layers_of_other_files(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    group, _sibling, _dirty = make_file_group_with_moved_dirty_style_layer(
        project, root, qgis_application
    )
    other = add_file_layer(project, "other", "other.gpkg", dirty_style=True)
    root.addLayer(other)

    with build_provider(project, group, qgis_application) as (provider, _view):
        items = provider.capture_style_items([group])

    assert len(items) == 1
    assert other not in items[0].layer_source.layers


def test_file_layer_listed_once_when_in_several_tree_nodes(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    group, sibling, _dirty = make_file_group_with_moved_dirty_style_layer(
        project, root, qgis_application
    )
    root.addLayer(sibling)

    with build_provider(project, group, qgis_application) as (provider, _view):
        items = provider.capture_style_items([group])

    layers = items[0].layer_source.layers
    assert layers.count(sibling) == 1


def test_data_sync_enabled_when_only_moved_out_layer_is_data_dirty(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    group = root.addGroup("file")
    group.setCustomProperty("rana/project_id", "project")
    group.setCustomProperty(GROUP_FILE_ID_KEY, "file.gpkg")
    sibling = add_file_layer(project, "sibling", "file.gpkg")
    group.addLayer(sibling)
    dirty = add_file_layer(project, "dirty", "file.gpkg")
    dirty.setCustomProperty("rana/data_sync_state", "dirty")
    group.addLayer(dirty)
    elsewhere = root.addGroup("elsewhere")
    node = group.findLayer(dirty.id())
    elsewhere.insertChildNode(0, node.clone())
    group.removeChildNode(node)

    with build_provider(project, group, qgis_application) as (provider, _view):
        menu = QMenu()
        actions = actions_by_text(provider.get_file_group_actions(menu, group))
        assert actions["Sync file data to Rana"].isEnabled()


def test_style_sync_clears_only_captured_layers_of_detached_group(qgis_application):
    project = QgsProject.instance()
    project.clear()
    root = project.layerTreeRoot()
    try:
        group, sibling, moved = make_file_group_with_moved_dirty_style_layer(
            project, root, qgis_application
        )
        sibling.styleChanged.emit()
        with build_provider(project, group, qgis_application) as (provider, _view):
            detached = group.clone()
            items = provider.capture_style_items([detached])

        task = StyleUploadTask([])
        task.rana_sync_keys = [sync_key("project", "file.gpkg")]
        loader, _communication = make_loader()
        loader.handle_sync_completed(
            task,
            STYLE_DIRTY_PROPERTY,
            "Styles saved to Rana.",
            [],
            cleared_layer_ids=items[0].layer_ids,
        )

        assert not has_unsynced_style(sibling)
        assert has_unsynced_style(moved)
    finally:
        project.clear()


def test_layer_of_other_file_dropped_into_group_does_not_change_its_file(
    qgis_application,
):
    project = QgsProject()
    root = project.layerTreeRoot()
    bar_layer = add_file_layer(project, "bar_layer", "bar.gpkg", "desc-bar")
    bar_group = add_file_group(root, "bar.gpkg", bar_layer)
    foo_layer = add_file_layer(project, "foo_layer", "foo.gpkg", "desc-foo")
    foo_layer.setCustomProperty("rana/data_sync_state", "dirty")
    foo_group = add_file_group(root, "foo.gpkg", foo_layer)
    foo_sibling = add_file_layer(project, "foo_sibling", "foo.gpkg", "desc-foo")
    foo_group.addLayer(foo_sibling)
    node = foo_group.findLayer(foo_layer.id())
    bar_group.insertChildNode(0, node.clone())
    foo_group.removeChildNode(node)

    assert LayerTreeMenuProvider.get_group_rana_ref(bar_group).file_id == "bar.gpkg"
    with build_provider(project, bar_group, qgis_application) as (provider, _view):
        menu = QMenu()
        bar_actions = actions_by_text(provider.get_file_group_actions(menu, bar_group))
        assert not bar_actions["Sync file data to Rana"].isEnabled()
        assert not bar_actions["Sync file style to Rana"].isEnabled()
    with build_provider(project, foo_group, qgis_application) as (provider, _view):
        menu = QMenu()
        foo_actions = actions_by_text(provider.get_file_group_actions(menu, foo_group))
        assert foo_actions["Sync file data to Rana"].isEnabled()


def test_non_rana_layer_at_index_zero_of_file_group_keeps_group_file_and_path(
    qgis_application, tmp_path
):
    project = QgsProject()
    root = project.layerTreeRoot()
    bar_path = tmp_path / "bar.gpkg"
    bar_layer = QgsVectorLayer(str(bar_path), "bar", "ogr")
    set_rana_refs(bar_layer, RanaFileLayerRef("project", "bar.gpkg", "desc-bar"))
    project.addMapLayer(bar_layer, False)
    bar_group = add_file_group(root, "bar.gpkg", bar_layer)
    foreign = QgsVectorLayer(str(tmp_path / "foreign.gpkg"), "foreign", "ogr")
    project.addMapLayer(foreign, False)
    bar_group.insertChildNode(0, QgsLayerTreeLayer(foreign))

    with build_provider(project, bar_group, qgis_application) as (provider, _view):
        data_items = provider.capture_data_items([bar_group])
        style_items = provider.capture_style_items([bar_group])

    assert [item.rana_ref.file_id for item in data_items] == ["bar.gpkg"]
    assert [item.local_file_path for item in data_items] == [bar_path]
    assert [item.file_ref_str for item in style_items] == ["file bar.gpkg"]
    assert [item.local_file_path for item in style_items] == [str(bar_path)]
    assert foreign not in style_items[0].layer_source.layers


def test_file_group_whose_layers_were_all_moved_out_offers_no_sync(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    group = root.addGroup("file")
    group.setCustomProperty("rana/project_id", "project")
    group.setCustomProperty(GROUP_FILE_ID_KEY, "file.gpkg")
    moved = add_file_layer(project, "moved", "file.gpkg", dirty_style=True)
    moved.setCustomProperty("rana/data_sync_state", "dirty")
    root.addGroup("elsewhere").addLayer(moved)

    with build_provider(project, group, qgis_application) as (provider, _view):
        menu = QMenu()
        actions = actions_by_text(provider.get_file_group_actions(menu, group))
        assert not actions["Sync file style to Rana"].isEnabled()
        assert not actions["Sync file data to Rana"].isEnabled()
        assert provider.capture_style_items([group]) == []
        assert provider.capture_data_items([group]) == []
