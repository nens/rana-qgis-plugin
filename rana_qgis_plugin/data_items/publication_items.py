"""Rana publication data items for the QGIS Browser."""

from __future__ import annotations

from typing import TYPE_CHECKING

from qgis.core import Qgis, QgsDataItem
from qgis.PyQt.QtWidgets import QAction

from rana_qgis_plugin.data_items.rana_actions import RanaAction
from rana_qgis_plugin.utils.generic import get_file_icon_name

if TYPE_CHECKING:
    from rana_qgis_plugin.loader import Loader


def notify_not_available(loader, action: RanaAction) -> None:
    """Show an info message that a publication action is not available yet."""
    loader.communication.bar_info(f"{action.value} is not available yet")


class RanaPublicationLayerDataItem(QgsDataItem):
    """Leaf item for a layer in a publication map or folder."""

    def __init__(
        self,
        parent: QgsDataItem,
        loader: Loader,
        layer: dict,
        file: dict | None,
        path: str,
    ):
        self.loader = loader
        self.layer = layer
        self.file = file
        super().__init__(
            Qgis.BrowserItemType.Custom, parent, layer["name"], path, "Rana"
        )
        self.setState(Qgis.BrowserItemState.Populated)
        if file is None:
            self.setIconName("mIconWarning.svg")
            self.setToolTip("File not found")
        else:
            self.setIconName(get_file_icon_name(file["data_type"]))

    def handleDoubleClick(self) -> bool:
        """Open this layer in QGIS (placeholder until opening is wired)."""
        if self.file is None:
            return False
        notify_not_available(self.loader, RanaAction.OPEN_IN_QGIS)
        return True

    def actions(self, parent) -> list:
        """Return the Open action, only when the layer's file exists."""
        if self.file is None:
            return []
        action = QAction(RanaAction.OPEN_IN_QGIS.value, parent)
        action.triggered.connect(lambda: self.handleDoubleClick())
        return [action]
