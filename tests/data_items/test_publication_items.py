from unittest.mock import MagicMock

from qgis.core import Qgis, QgsDataItem

from rana_qgis_plugin.data_items.publication_items import (
    RanaPublicationLayerDataItem,
)
from rana_qgis_plugin.data_items.rana_actions import RanaAction


def make_parent():
    return QgsDataItem(Qgis.BrowserItemType.Custom, None, "Rana", "Rana")


def make_layer_item(loader, file):
    layer = {"name": "Layer", "file_path": "file-id"}
    return RanaPublicationLayerDataItem(
        make_parent(), loader, layer, file, "map:1/0:Layer"
    )


def test_layer_with_file_offers_open_action(qgis_application):
    loader = MagicMock()
    item = make_layer_item(loader, {"id": "file-id", "data_type": "vector"})

    assert item.toolTip() == ""
    actions = item.actions(None)
    assert len(actions) == 1
    assert actions[0].text() == RanaAction.OPEN_IN_QGIS.value

    actions[0].trigger()

    loader.communication.bar_info.assert_called_once()
    assert "Open" in loader.communication.bar_info.call_args.args[0]


def test_layer_without_file_is_marked_not_found(qgis_application):
    item = make_layer_item(MagicMock(), None)

    assert item.toolTip() == "File not found"
    assert item.actions(None) == []


def test_double_click_with_file_opens_and_returns_true(qgis_application):
    loader = MagicMock()
    item = make_layer_item(loader, {"id": "file-id", "data_type": "vector"})

    assert item.handleDoubleClick() is True
    loader.communication.bar_info.assert_called_once()


def test_double_click_without_file_returns_false(qgis_application):
    loader = MagicMock()
    item = make_layer_item(loader, None)

    assert item.handleDoubleClick() is False
    loader.communication.bar_info.assert_not_called()
