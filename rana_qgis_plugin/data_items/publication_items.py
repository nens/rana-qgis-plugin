"""Rana publication data items for the QGIS Browser."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from qgis.core import Qgis, QgsDataItem, QgsErrorItem
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.data_items.rana_actions import RanaAction
from rana_qgis_plugin.icons import dir_icon
from rana_qgis_plugin.network_manager import NetworkUnavailableError
from rana_qgis_plugin.utils.api import (
    RanaFetchError,
    get_publication_version_details,
    get_publication_version_files,
)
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


def build_layer_items(
    parent: QgsDataItem, loader: Loader, layers: list[dict], files_by_id: dict
) -> list[QgsDataItem]:
    """Build publication folder and layer children in API order."""
    children: list[QgsDataItem] = []
    for index, layer in enumerate(layers):
        name = layer["name"]
        path = f"{parent.path()}/{index}:{QgsDataItem.pathComponent(name)}"
        if layer["type"] == "folder":
            folder = RanaPublicationFolderDataItem(parent, loader, name, path, [])
            for child in build_layer_items(
                folder, loader, layer["layers"], files_by_id
            ):
                folder.addChildItem(child)
            children.append(folder)
        elif layer["type"] == "layer":
            children.append(
                RanaPublicationLayerDataItem(
                    parent,
                    loader,
                    layer,
                    files_by_id.get(layer["file_path"]),
                    path,
                )
            )
        children[-1].setSortKey(f"{index}:{name.lower()}")
    return children


class RanaPublicationFolderDataItem(QgsDataItem):
    """Populated publication map or folder containing layer items."""

    def __init__(
        self,
        parent: QgsDataItem,
        loader: Loader,
        display_name: str,
        path: str,
        children: list[QgsDataItem],
    ):
        self.loader = loader
        self._icon_loaded = False
        super().__init__(
            Qgis.BrowserItemType.Collection, parent, display_name, path, "Rana"
        )
        for child in children:
            self.addChildItem(child)
        self.setState(Qgis.BrowserItemState.Populated)

    def icon(self) -> QIcon:
        """Create the folder icon lazily on the GUI thread."""
        if not self._icon_loaded:
            self.setIcon(dir_icon)
            self._icon_loaded = True
        return super().icon()

    def actions(self, parent) -> list:
        """Return the unavailable Open all action."""
        action = QAction(RanaAction.OPEN_ALL.value, parent)
        action.triggered.connect(
            lambda: notify_not_available(self.loader, RanaAction.OPEN_ALL)
        )
        return [action]


class RanaPublicationDataItem(QgsDataItem):
    """Publication item that eagerly builds its latest published version."""

    def __init__(
        self,
        parent: QgsDataItem,
        loader: Loader,
        publication: dict,
        error_signals: ApiErrorSignals,
    ):
        self.loader = loader
        self.publication = publication
        self.error_signals = error_signals
        super().__init__(
            Qgis.BrowserItemType.Collection,
            parent,
            publication["name"],
            f"{parent.path()}/{publication['id']}",
            "Rana",
        )
        self.setCapabilitiesV2(
            cast(
                Qgis.BrowserItemCapabilities,
                Qgis.BrowserItemCapability.Fertile
                | Qgis.BrowserItemCapability.Collapse,
            )
        )

    def createChildren(self) -> list:
        """Fetch the latest version and build its map subtrees."""
        publication_id = self.publication["id"]
        try:
            version = get_publication_version_details(publication_id, latest=True)
        except NetworkUnavailableError:
            self.error_signals.connection_lost.emit()
            return [QgsErrorItem(self, "No connection to Rana", self.path())]
        except RanaFetchError as error:
            if error.status_code == 404:
                return [QgsErrorItem(self, "No published version", self.path())]
            self.error_signals.fetch_error_occurred.emit(str(error), True)
            return [QgsErrorItem(self, "Failed to load publication", self.path())]

        try:
            files = get_publication_version_files(publication_id, version["version"])
        except NetworkUnavailableError:
            self.error_signals.connection_lost.emit()
            return [QgsErrorItem(self, "No connection to Rana", self.path())]
        except RanaFetchError as error:
            self.error_signals.fetch_error_occurred.emit(str(error), True)
            return [QgsErrorItem(self, "Failed to load publication", self.path())]

        files_by_id = {item["file"]["id"]: item["file"] for item in files["items"]}
        maps = []
        for index, map_data in enumerate(version["maps"]):
            map_item = RanaPublicationFolderDataItem(
                self,
                self.loader,
                map_data["name"],
                f"{self.path()}/map:{map_data['map_id']}",
                [],
            )
            for child in build_layer_items(
                map_item, self.loader, map_data["layers"], files_by_id
            ):
                map_item.addChildItem(child)
            map_item.setSortKey(f"{index}:{map_data['name'].lower()}")
            maps.append(map_item)
        return maps
