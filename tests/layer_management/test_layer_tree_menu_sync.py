from pathlib import Path
from unittest.mock import patch

import pytest
from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtWidgets import QDialog

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.layer_management import layer_tree_menu
from rana_qgis_plugin.layer_management.close_sync_prompt import file_style_changes
from rana_qgis_plugin.layer_management.layer_dirty_flags import STYLE_DIRTY_PROPERTY
from rana_qgis_plugin.layer_management.layer_manager import RanaFileLayerRef
from rana_qgis_plugin.layer_management.layer_tree_menu import LayerTreeMenuProvider
from rana_qgis_plugin.layer_management.sync_changes import (
    SyncChanges,
    SyncKind,
    file_key,
)
from rana_qgis_plugin.layer_management.sync_lock import LayerLockRegistry
from rana_qgis_plugin.utils.data_models import (
    DataType,
    StyleUploadItem,
    UploadableLayerItem,
)
from rana_qgis_plugin.workers.styling import discard_layer_sources
from tests.layer_management.sync_prompt_helpers import (
    ChoiceRecorder,
    add_file_group,
    make_linked_layer,
)


class FakeInterface:
    def mainWindow(self):
        return None


class FakeLoader:
    def __init__(self):
        self.data_items = None
        self.data_message = None
        self.style_items = None

    def upload_existing_files(self, items, message=None):
        self.data_items = items
        self.data_message = message

    def upload_styles(self, items):
        self.style_items = items


class FakeSyncDialog:
    def __init__(self, *args, selected, message=None):
        self._selected = selected
        self._message = message

    def exec(self):
        return QDialog.DialogCode.Accepted

    def selected(self, kind):
        return self._selected

    def message(self):
        return self._message


@pytest.mark.parametrize("kind", [SyncKind.DATA, SyncKind.STYLE])
def test_sync_dispatches_only_selected_items(kind, qgis_application):
    loader = FakeLoader()
    provider = LayerTreeMenuProvider(
        FakeInterface(), LayerLockRegistry(), ApiErrorSignals(), loader=loader
    )
    data_items = [
        UploadableLayerItem(
            RanaFileLayerRef("project", "first.gpkg", descriptor_id="desc-1"),
            Path("first.gpkg"),
            "first",
            "project",
        ),
        UploadableLayerItem(
            RanaFileLayerRef("project", "second.gpkg", descriptor_id="desc-2"),
            Path("second.gpkg"),
            "second",
            "project",
        ),
    ]
    style_items = [
        StyleUploadItem(
            data_type=DataType.vector,
            local_file_path="first.gpkg",
            file_ref_str="file first.gpkg",
            upload_func=lambda files: None,
            project_id="project",
            descriptor_id="desc-1",
        ),
        StyleUploadItem(
            data_type=DataType.vector,
            local_file_path="second.gpkg",
            file_ref_str="file second.gpkg",
            upload_func=lambda files: None,
            project_id="project",
            descriptor_id="desc-2",
        ),
    ]
    selected = (
        file_key("project", "desc-1", "first.gpkg")
        if kind is SyncKind.DATA
        else file_key("project", "desc-1", None)
    )

    with (
        patch.object(provider, "capture_data_items", return_value=data_items),
        patch.object(provider, "capture_style_items", return_value=style_items),
        patch.object(provider, "collect_sync_changes", return_value=SyncChanges()),
        patch.object(
            layer_tree_menu,
            "SyncDialog",
            return_value=FakeSyncDialog(selected={selected}),
        ),
    ):
        provider.sync(kind, [])

    uploaded = loader.data_items if kind is SyncKind.DATA else loader.style_items
    assert uploaded == [data_items[0] if kind is SyncKind.DATA else style_items[0]]


@pytest.mark.parametrize("kind", [SyncKind.DATA, SyncKind.STYLE])
def test_sync_dispatches_the_file_the_user_kept_checked(kind, qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    groups = []
    for file_id in ("first.gpkg", "second.gpkg"):
        layer = make_linked_layer(
            QgsVectorLayer("Point?crs=EPSG:4326", file_id, "memory"), file_id
        )
        project.addMapLayer(layer, False)
        if kind is SyncKind.DATA:
            layer.setCustomProperty("rana/data_sync_state", "dirty")
        else:
            layer.setCustomProperty("rana/style_dirty", True)
        groups.append(add_file_group(root, file_id, layer))

    loader = FakeLoader()
    provider = LayerTreeMenuProvider(
        FakeInterface(), LayerLockRegistry(), ApiErrorSignals(), loader=loader
    )
    with ChoiceRecorder(
        layer_tree_menu,
        "Continue sync",
        unchecked=frozenset({"second.gpkg"}),
    ):
        provider.sync(kind, groups)

    uploaded = loader.data_items if kind is SyncKind.DATA else loader.style_items
    assert uploaded is not None
    assert len(uploaded) == 1
    if kind is SyncKind.DATA:
        assert uploaded[0].rana_ref.file_id == "first.gpkg"
    else:
        assert uploaded[0].descriptor_id == "first.gpkg"


@pytest.fixture
def file_layer_moved_out_of_its_group(qgis_application):
    """A file group with one layer, a style-dirty layer of the same file moved to
    the root, and a style-dirty layer of another file."""
    project = QgsProject.instance()
    project.clear()
    root = project.layerTreeRoot()
    inside = make_linked_layer(QgsVectorLayer("Point", "inside", "memory"), "a.gpkg")
    moved = make_linked_layer(QgsVectorLayer("Point", "moved", "memory"), "a.gpkg")
    other = make_linked_layer(QgsVectorLayer("Point", "other", "memory"), "b.gpkg")
    for layer in (moved, other):
        layer.setCustomProperty(STYLE_DIRTY_PROPERTY, True)
    project.addMapLayers([inside, moved, other], False)
    group = add_file_group(root, "a.gpkg", inside)
    root.addLayer(moved)
    root.addLayer(other)
    yield group
    project.clear()


def test_style_items_take_every_layer_of_the_file_also_outside_its_group(
    file_layer_moved_out_of_its_group,
):
    provider = LayerTreeMenuProvider(
        FakeInterface(), LayerLockRegistry(), ApiErrorSignals()
    )

    items = provider.capture_style_items([file_layer_moved_out_of_its_group])

    try:
        assert len(items) == 1
        snapshots = items[0].layer_source.snapshots
        assert [snapshot.name for snapshot in snapshots] == ["inside", "moved"]
    finally:
        discard_layer_sources(items)


def test_style_sync_dialog_lists_the_file_layer_outside_its_group(
    file_layer_moved_out_of_its_group,
):
    provider = LayerTreeMenuProvider(
        FakeInterface(), LayerLockRegistry(), ApiErrorSignals()
    )

    changes = provider.collect_sync_changes(
        SyncKind.STYLE, [file_layer_moved_out_of_its_group]
    )

    assert {
        changed.path: [layer.name for layer in changed.layers]
        for changed in changes.style.values()
    } == {"a.gpkg": ["moved"]}


def test_close_prompt_style_changes_list_the_file_layer_outside_its_group(
    file_layer_moved_out_of_its_group,
):
    changes = file_style_changes([file_layer_moved_out_of_its_group])

    assert {
        changed.path: [layer.name for layer in changed.layers]
        for changed in changes.style.values()
    } == {"a.gpkg": ["moved"]}
    assert changes.data == {}
