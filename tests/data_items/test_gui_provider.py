from unittest.mock import MagicMock, Mock, patch

import pytest
from qgis.core import QgsProject
from qgis.PyQt.QtWidgets import QAction, QMenu

from rana_qgis_plugin.data_items.file_items import (
    RanaFileDataItem,
    RanaFileFolderDataItem,
    RanaFileLayerDataItem,
    RanaFilesDataItem,
)
from rana_qgis_plugin.data_items.gui_provider import (
    RanaDataItemGuiProvider,
    SelectionKind,
    classify_selection,
    merge_multi_select_actions,
)
from rana_qgis_plugin.data_items.project_item import RanaProjectDataItem
from rana_qgis_plugin.data_items.publication_items import (
    RanaPublicationDataItem,
    RanaPublicationFolderDataItem,
    RanaPublicationLayerDataItem,
)
from rana_qgis_plugin.data_items.rana_actions import RanaAction
from rana_qgis_plugin.data_items.table_item import RanaTableDataItem
from rana_qgis_plugin.utils.data_models import (
    OpenScenarioRequest,
    OpenScenarioWmsRequest,
    OpenVectorFileRequest,
    VectorLayerRef,
    VectorTableRef,
)


def test_open_selected_layers_aggregates_by_file():
    loader = MagicMock()
    project = {"id": "project", "name": "Project"}
    parent = Mock(spec=RanaFileDataItem)
    parent.project = project
    parent.file_item = {"id": "roads.gpkg", "data_type": "vector"}
    layer_items = []
    for name, layer_id in (("roads", "r"), ("buildings", "b")):
        item = Mock(spec=RanaFileLayerDataItem)
        item.parent.return_value = parent
        item.name.return_value = name
        item.layer_id = layer_id
        item.loader = loader
        layer_items.append(item)

    RanaDataItemGuiProvider.open_selected_items(layer_items)

    loader.open_items.assert_called_once_with(
        [
            OpenVectorFileRequest(
                project,
                parent.file_item,
                (
                    VectorLayerRef(name="roads", id="r"),
                    VectorLayerRef(name="buildings", id="b"),
                ),
            )
        ]
    )


def test_open_selected_layers_and_table_aggregate_by_file():
    loader = MagicMock()
    project = {"id": "project", "name": "Project"}
    parent = Mock(spec=RanaFileDataItem)
    parent.project = project
    parent.file_item = {"id": "roads.gpkg", "data_type": "vector"}
    layer = Mock(spec=RanaFileLayerDataItem)
    layer.parent.return_value = parent
    layer.name.return_value = "roads"
    layer.layer_id = "layer-id"
    layer.loader = loader
    table = Mock(spec=RanaTableDataItem)
    table.parent.return_value = parent
    table.table_id = "road_attributes"
    table.loader = loader

    RanaDataItemGuiProvider.open_selected_items([layer, table])

    loader.open_items.assert_called_once_with(
        [
            OpenVectorFileRequest(
                project=project,
                file_item=parent.file_item,
                children=(
                    VectorLayerRef(name="roads", id="layer-id"),
                    VectorTableRef(name="road_attributes", id="road_attributes"),
                ),
            )
        ]
    )


def fake(cls):
    return Mock(spec=cls)


@pytest.mark.parametrize(
    "items, expected",
    [
        ([], SelectionKind.SINGLE),
        ([fake(RanaFileDataItem)], SelectionKind.SINGLE),
        (
            [fake(RanaFileDataItem), fake(RanaFileFolderDataItem)],
            SelectionKind.VALID_MULTI,
        ),
        (
            [fake(RanaFileFolderDataItem), fake(RanaFileFolderDataItem)],
            SelectionKind.VALID_MULTI,
        ),
        (
            [fake(RanaFileLayerDataItem), fake(RanaTableDataItem)],
            SelectionKind.VALID_MULTI,
        ),
        (
            [fake(RanaPublicationFolderDataItem), fake(RanaPublicationFolderDataItem)],
            SelectionKind.VALID_MULTI,
        ),
        (
            [fake(RanaPublicationFolderDataItem), fake(RanaPublicationLayerDataItem)],
            SelectionKind.VALID_MULTI,
        ),
        (
            [fake(RanaPublicationDataItem), fake(RanaPublicationDataItem)],
            SelectionKind.VALID_MULTI,
        ),
        (
            [fake(RanaPublicationDataItem), fake(RanaPublicationFolderDataItem)],
            SelectionKind.VALID_MULTI,
        ),
        (
            [fake(RanaPublicationDataItem), fake(RanaProjectDataItem)],
            SelectionKind.INVALID_MULTI,
        ),
        (
            [fake(RanaPublicationLayerDataItem), fake(RanaFileLayerDataItem)],
            SelectionKind.INVALID_MULTI,
        ),
        (
            [fake(RanaProjectDataItem), fake(RanaProjectDataItem)],
            SelectionKind.INVALID_MULTI,
        ),
        (
            [fake(RanaProjectDataItem), fake(RanaFileDataItem)],
            SelectionKind.INVALID_MULTI,
        ),
        (
            [fake(RanaFileFolderDataItem), fake(RanaFilesDataItem)],
            SelectionKind.INVALID_MULTI,
        ),
        (
            [fake(RanaFilesDataItem), fake(RanaFilesDataItem)],
            SelectionKind.INVALID_MULTI,
        ),
    ],
)
def test_classify_selection(items, expected):
    assert classify_selection(items) == expected


def test_merge_multi_select_actions_keeps_only_common_whitelisted(qgis_application):
    rename = QAction(RanaAction.RENAME.value)
    delete = QAction(RanaAction.DELETE.value)
    refresh = QAction(RanaAction.REFRESH.value)
    primary_actions = [rename, delete, refresh]

    result = merge_multi_select_actions(
        primary_actions,
        per_item_action_texts=[
            {RanaAction.RENAME.value, RanaAction.DELETE.value},  # item A
            {RanaAction.DELETE.value, RanaAction.REFRESH.value},  # item B lacks RENAME
        ],
        whitelist=[RanaAction.DELETE, RanaAction.REFRESH],
    )

    # DELETE is common to both items AND whitelisted -> kept.
    # RENAME is whitelist-excluded here; REFRESH isn't common to both items.
    assert result == [delete]


def test_merge_multi_select_actions_empty_whitelist_keeps_nothing(qgis_application):
    primary_actions = [QAction(RanaAction.DELETE.value)]

    result = merge_multi_select_actions(
        primary_actions,
        per_item_action_texts=[
            {RanaAction.DELETE.value},
            {RanaAction.DELETE.value},
        ],
        whitelist=[],
    )

    assert result == []


def test_merge_multi_select_actions_no_items_keeps_nothing(qgis_application):
    result = merge_multi_select_actions(
        [], per_item_action_texts=[], whitelist=[RanaAction.DELETE]
    )

    assert result == []


def test_open_selected_items_includes_scenarios_in_batch():
    loader = MagicMock()
    project = {"id": "project", "name": "Project", "slug": "project"}
    scenario_files = [
        {"id": "scenario-1.json", "descriptor_id": "descriptor-1"},
        {"id": "scenario-2.json", "descriptor_id": "descriptor-2"},
    ]
    items = []
    for file_item in scenario_files:
        item = Mock(spec=RanaFileDataItem)
        item.data_type = "scenario"
        item.project = project
        item.file_item = file_item
        item.loader = loader
        items.append(item)

    RanaDataItemGuiProvider.open_selected_items(items)

    loader.open_items.assert_called_once_with(
        [OpenScenarioRequest(project, file_item) for file_item in scenario_files]
    )


def test_open_selected_wms_dispatches_scenario_requests():
    loader = MagicMock()
    project = {"id": "project", "name": "Project"}
    scenario_files = [
        {"id": "scenario-1", "descriptor_id": "descriptor-1"},
        {"id": "scenario-2", "descriptor_id": "descriptor-2"},
    ]
    items = []
    for file_item in scenario_files:
        item = Mock(spec=RanaFileDataItem)
        item.data_type = "scenario"
        item.project = project
        item.file_item = file_item
        item.loader = loader
        items.append(item)

    RanaDataItemGuiProvider.open_selected_wms(items)

    loader.open_scenario_wms_batch.assert_called_once_with(
        [OpenScenarioWmsRequest(project, file_item) for file_item in scenario_files]
    )


def test_multi_select_menu_keeps_open_in_qgis_for_scenarios(qgis_application):
    menu = QMenu()
    first = Mock(spec=RanaFileDataItem)
    second = Mock(spec=RanaFileDataItem)
    for item in (first, second):
        item.data_type = "scenario"
        item.actions.return_value = [QAction(RanaAction.OPEN_IN_QGIS.value)]

    provider = RanaDataItemGuiProvider()
    provider.populateContextMenu(first, menu, [first, second], MagicMock())

    assert [action.text() for action in menu.actions()] == [
        RanaAction.OPEN_IN_QGIS.value
    ]


def test_multi_select_menu_keeps_open_wms_for_scenarios(qgis_application):
    menu = QMenu()
    first = Mock(spec=RanaFileDataItem)
    second = Mock(spec=RanaFileDataItem)
    for item in (first, second):
        item.data_type = "scenario"
        item.actions.return_value = [QAction(RanaAction.OPEN_WMS.value)]

    provider = RanaDataItemGuiProvider()
    provider.populateContextMenu(first, menu, [first, second], MagicMock())

    assert [action.text() for action in menu.actions()] == [RanaAction.OPEN_WMS.value]


def make_publication_layer_mock(loader=None, file=None, missing=False):
    item = Mock(spec=RanaPublicationLayerDataItem)
    item.loader = loader
    item.file = None if missing else (file or {"id": "file-id"})
    item.actions.return_value = (
        [] if missing else [QAction(RanaAction.OPEN_IN_QGIS.value)]
    )
    return item


def make_publication_folder_mock(loader=None):
    item = Mock(spec=RanaPublicationFolderDataItem)
    item.loader = loader
    item.actions.return_value = [QAction(RanaAction.OPEN_IN_QGIS.value)]
    return item


def make_publication_mock(loader=None, publication_id="publication-id"):
    item = Mock(spec=RanaPublicationDataItem)
    item.loader = loader
    item.project = {"id": "project-id"}
    item.publication = {"id": publication_id}
    item.actions.return_value = [
        QAction(RanaAction.OPEN_IN_QGIS.value),
        QAction(RanaAction.REFRESH.value),
    ]
    return item


def test_multi_select_menu_refreshes_publications_as_a_batch(qgis_application):
    QgsProject.instance().clear()
    menu = QMenu()
    first = make_publication_mock(publication_id="first")
    second = make_publication_mock(publication_id="second")

    provider = RanaDataItemGuiProvider()
    provider.populateContextMenu(first, menu, [first, second], MagicMock())

    assert [action.text() for action in menu.actions()] == [
        RanaAction.OPEN_IN_QGIS.value,
        RanaAction.REFRESH.value,
    ]
    menu.actions()[1].trigger()

    for publication in (first, second):
        publication.depopulate.assert_called_once()
        publication.refresh.assert_called_once()


@pytest.mark.parametrize(
    "other_factory",
    [make_publication_folder_mock, make_publication_layer_mock],
)
def test_multi_select_menu_does_not_refresh_non_publication_items(
    other_factory, qgis_application
):
    menu = QMenu()
    publication = make_publication_mock()
    other = other_factory()

    provider = RanaDataItemGuiProvider()
    provider.populateContextMenu(publication, menu, [publication, other], MagicMock())

    assert RanaAction.REFRESH.value not in [action.text() for action in menu.actions()]


def test_multi_select_menu_open_for_publication_folders_opens_selection(
    qgis_application,
):
    loader = MagicMock()
    menu = QMenu()
    first = make_publication_folder_mock(loader)
    second = make_publication_folder_mock(loader)
    first.children.return_value = []
    second.children.return_value = []

    provider = RanaDataItemGuiProvider()
    provider.populateContextMenu(first, menu, [first, second], MagicMock())

    assert [action.text() for action in menu.actions()] == [
        RanaAction.OPEN_IN_QGIS.value
    ]
    with patch(
        "rana_qgis_plugin.data_items.gui_provider.open_publication_items_when_populated"
    ) as open_items:
        menu.actions()[0].trigger()

    open_items.assert_called_once_with(loader, [first, second])


def test_multi_select_menu_open_for_publication_layers_opens_selection(
    qgis_application,
):
    loader = MagicMock()
    menu = QMenu()
    first = make_publication_layer_mock(loader)
    second = make_publication_layer_mock(loader)

    provider = RanaDataItemGuiProvider()
    provider.populateContextMenu(first, menu, [first, second], MagicMock())

    assert [action.text() for action in menu.actions()] == [
        RanaAction.OPEN_IN_QGIS.value
    ]
    with patch(
        "rana_qgis_plugin.data_items.gui_provider.open_publication_items_when_populated"
    ) as open_items:
        menu.actions()[0].trigger()

    open_items.assert_called_once_with(loader, [first, second])


def test_multi_select_menu_mixed_folder_and_layer_keeps_open(qgis_application):
    menu = QMenu()
    folder = make_publication_folder_mock()
    layer = make_publication_layer_mock()

    provider = RanaDataItemGuiProvider()
    provider.populateContextMenu(folder, menu, [folder, layer], MagicMock())

    assert [action.text() for action in menu.actions()] == [
        RanaAction.OPEN_IN_QGIS.value
    ]


def test_multi_select_menu_ignores_layers_with_missing_file(qgis_application):
    menu = QMenu()
    layer = make_publication_layer_mock()
    missing = make_publication_layer_mock(missing=True)

    provider = RanaDataItemGuiProvider()
    provider.populateContextMenu(layer, menu, [layer, missing], MagicMock())

    assert [action.text() for action in menu.actions()] == [
        RanaAction.OPEN_IN_QGIS.value
    ]


def test_multi_select_menu_is_empty_when_all_layers_miss_their_file(qgis_application):
    menu = QMenu()
    first = make_publication_layer_mock(missing=True)
    second = make_publication_layer_mock(missing=True)

    provider = RanaDataItemGuiProvider()
    provider.populateContextMenu(first, menu, [first, second], MagicMock())

    assert menu.actions() == []
