"""Rana project folder Browser data item."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional, cast

from qgis.core import Qgis, QgsDataItem, QgsErrorItem
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices, QIcon
from qgis.PyQt.QtWidgets import QAction, QMenu, QMessageBox

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.data_items.rana_actions import (
    RanaAction,
    create_separator,
    get_action_tooltip,
    get_file_actions,
    get_folder_actions,
)
from rana_qgis_plugin.data_items.table_item import RanaTableDataItem
from rana_qgis_plugin.icons import dir_icon, download_icon, new_icon, upload_icon
from rana_qgis_plugin.network_manager import NetworkUnavailableError
from rana_qgis_plugin.utils.api import (
    RanaFetchError,
    get_tenant_file_descriptor,
    get_tenant_project_file,
    get_tenant_project_files,
)
from rana_qgis_plugin.utils.data_models import (
    OpenFileRequest,
    OpenFolderRequest,
    OpenScenarioRequest,
    OpenScenarioWmsRequest,
    OpenSchematisationRequest,
    OpenVectorFileRequest,
    VectorLayerRef,
)
from rana_qgis_plugin.utils.generic import (
    busy_cursor,
    get_file_icon_name,
    get_rana_file_url,
)
from rana_qgis_plugin.widgets.file_info_dialog import (
    FileInfoDialog,
    SchematisationFileInfoDialog,
)
from rana_qgis_plugin.widgets.name_input_dialog import NameInputDialog
from rana_qgis_plugin.widgets.version_history_dialog import (
    RanaHistoryDialog,
    SchematisationRevisionHistoryDialog,
)

if TYPE_CHECKING:
    from rana_qgis_plugin.loader import Loader


class RanaFileFolderDataItem(QgsDataItem):
    """Lazy-loading container for one level of a Rana project folder."""

    def __init__(
        self,
        parent: QgsDataItem,
        loader: Loader,
        project: dict,
        folder_path: str,
        display_name: str,
        error_signals: ApiErrorSignals,
    ):
        self.loader = loader
        self.project = project
        self.folder_path = folder_path
        self.error_signals = error_signals
        self._icon_loaded = False
        super().__init__(
            Qgis.BrowserItemType.Collection,
            parent,
            display_name,
            f"{parent.path()}/{folder_path}"
            if folder_path
            else f"{parent.path()}/files",
            "Rana",
        )
        self.setSortKey(f"0:{display_name.lower()}")
        self.setCapabilitiesV2(
            cast(
                Qgis.BrowserItemCapabilities,
                Qgis.BrowserItemCapability.Fertile
                | Qgis.BrowserItemCapability.Collapse
                | Qgis.BrowserItemCapability.RefreshChildrenWhenItemIsRefreshed,
            )
        )

    def icon(self) -> QIcon:
        """Create the bundled icon lazily on the GUI thread, as QGIS calls this there."""
        if not self._icon_loaded:
            self.setIcon(dir_icon)
            self._icon_loaded = True
        return super().icon()

    def createChildren(self) -> list:
        """Fetch and return the immediate contents of this folder."""
        params = {"path": self.folder_path} if self.folder_path else None
        try:
            files = get_tenant_project_files(self.project["id"], params=params)
        except NetworkUnavailableError:
            self.error_signals.connection_lost.emit()
            return [QgsErrorItem(self, "No connection to Rana", self.path())]
        except RanaFetchError as e:
            self.error_signals.fetch_error_occurred.emit(str(e), True)
            return [QgsErrorItem(self, "Failed to load files", self.path())]

        return [self.create_child_item(item) for item in files]

    def actions(self, parent) -> list:
        """Return unconnected folder context-menu actions."""
        actions = []
        for action in get_folder_actions(is_root=not self.folder_path):
            if action is RanaAction.DELETE:
                actions.append(create_separator(parent))
            q_action = QAction(action.value, parent)
            q_action.setIcon(action.icon)
            q_action.setToolTip(get_action_tooltip(action))
            if action is RanaAction.OPEN_IN_QGIS:
                q_action.triggered.connect(
                    lambda: self.loader.open_items(
                        [OpenFolderRequest(self.project, self.folder_path)]
                    )
                )
            elif action is RanaAction.UPLOAD_FILES:
                q_action.triggered.connect(
                    lambda: self.loader.upload_files(
                        {"id": self.project["id"]},
                        self.folder_path,
                        parent,
                        refresh_callback=self.refresh_if_populated,
                    )
                )
            elif action is RanaAction.ADD_SCHEMATISATION:
                submenu = QMenu(parent)
                routes = (
                    (
                        download_icon,
                        "Import from catalogue",
                        lambda: self.loader.import_schematisation_from_hcc(
                            self.project,
                            self.folder_path,
                            parent,
                            refresh_callback=self.refresh_if_populated,
                        ),
                    ),
                    (
                        upload_icon,
                        "Upload existing",
                        lambda: self.loader.upload_existing_schematisation(
                            self.project,
                            self.folder_path,
                            parent,
                            refresh_callback=self.refresh_if_populated,
                            error_signals=self.error_signals,
                        ),
                    ),
                    (
                        new_icon,
                        "From scratch",
                        lambda: self.loader.create_schematisation_from_scratch(
                            self.project,
                            self.folder_path,
                            parent,
                            refresh_callback=self.refresh_if_populated,
                            error_signals=self.error_signals,
                        ),
                    ),
                )
                for icon, label, handler in routes:
                    route_action = submenu.addAction(icon, label)
                    route_action.triggered.connect(
                        lambda checked=False, callback=handler: callback()
                    )
                q_action.setMenu(submenu)
            elif action is RanaAction.REFRESH:
                q_action.triggered.connect(lambda: self.refresh())
            elif action is RanaAction.DELETE:
                q_action.triggered.connect(lambda: self.delete_folder(parent))
            elif action is RanaAction.CREATE_DIRECTORY:
                q_action.triggered.connect(lambda: self.create_subfolder(parent))
            elif action is RanaAction.RENAME:
                q_action.triggered.connect(lambda: self.rename_folder(parent))
            elif action is RanaAction.OPEN_IN_BROWSER:
                q_action.triggered.connect(
                    lambda: QDesktopServices.openUrl(
                        QUrl(
                            get_rana_file_url(
                                self.project.get("slug", ""), self.folder_path
                            )
                        )
                    )
                )
            elif action is RanaAction.VERSION_HISTORY:
                q_action.triggered.connect(lambda: self.show_history(parent))
            actions.append(q_action)
        return actions

    def show_history(self, parent) -> None:
        """Open generic history for this folder or the Files root."""
        RanaHistoryDialog(
            self.project["id"],
            self.folder_path,
            self.error_signals,
            parent,
        ).exec()

    def refresh_if_populated(self) -> None:
        """Refresh this folder if it has already been populated."""
        if self.state() == Qgis.BrowserItemState.Populated:
            self.refresh()

    def delete_folder(self, parent) -> None:
        """Confirm and delete this folder, then refresh its parent item."""
        if (
            QMessageBox.question(
                parent,
                "Delete folder",
                f"Delete '{self.name()}' and all its contents?",
                QMessageBox.StandardButton.Yes,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return

        with busy_cursor():
            error = self.loader.delete_folder(self.project["id"], self.folder_path)
        if error:
            self.loader.communication.show_error(error, parent=parent)
            return
        parent_item = self.parent()
        if parent_item is not None:
            parent_item.refresh()

    def create_subfolder(self, parent) -> None:
        """Open a dialog to create a new subfolder inside this folder."""

        def submit(name: str) -> str | None:
            with busy_cursor():
                return self.loader.create_folder(
                    self.project["id"], self.folder_path, name
                )

        dialog = NameInputDialog(
            "Create folder",
            "Folder name:",
            "",
            submit,
            parent,
        )
        if dialog.exec() == NameInputDialog.DialogCode.Accepted:
            self.refresh_if_populated()

    def rename_folder(self, parent) -> None:
        """Open a dialog to rename this folder."""
        current_name = self.name()

        def submit(name: str) -> str | None:
            with busy_cursor():
                return self.loader.rename_item(
                    self.project["id"], self.folder_path, name, is_folder=True
                )

        dialog = NameInputDialog(
            "Rename folder",
            "New name:",
            current_name,
            submit,
            parent,
        )
        if dialog.exec() == NameInputDialog.DialogCode.Accepted:
            parent_item = self.parent()
            if parent_item is not None:
                parent_item.refresh()

    def create_child_item(self, item: dict) -> QgsDataItem:
        """Create a folder or file child item."""
        is_directory = item["type"] == "directory"
        display_name = item["id"].rstrip("/").rsplit("/", 1)[-1]
        if is_directory:
            return RanaFileFolderDataItem(
                self,
                self.loader,
                self.project,
                item["id"],
                display_name,
                self.error_signals,
            )
        return RanaFileDataItem(
            self,
            self.loader,
            self.project,
            item,
            display_name,
            self.error_signals,
        )


class RanaFilesDataItem(RanaFileFolderDataItem):
    """Container for the files belonging to a Rana project."""

    def __init__(
        self,
        parent: QgsDataItem,
        loader: Loader,
        project: dict,
        error_signals: ApiErrorSignals,
    ):
        super().__init__(parent, loader, project, "", "Files", error_signals)
        self.setCapabilitiesV2(
            cast(
                Qgis.BrowserItemCapabilities,
                Qgis.BrowserItemCapability.Fertile
                | Qgis.BrowserItemCapability.Collapse
                | Qgis.BrowserItemCapability.RefreshChildrenWhenItemIsRefreshed,
            )
        )

    # TODO add not implemented create and rename that raise


class RanaFileDataItem(QgsDataItem):
    """Browser item representing one file in a Rana project."""

    def __init__(
        self,
        parent: QgsDataItem,
        loader: Loader,
        project: dict,
        file_item: dict,
        display_name: str,
        error_signals: ApiErrorSignals,
    ):
        self.loader = loader
        self.project_id = project["id"]
        self.project = project
        self.file_item = file_item
        self.data_type = file_item.get("data_type", "")
        self.descriptor_id = file_item.get("descriptor_id")
        self.error_signals = error_signals
        super().__init__(
            Qgis.BrowserItemType.Custom,
            parent,
            display_name,
            f"{parent.path()}/{file_item['id']}",
            "Rana",
        )
        self.setIconName(get_file_icon_name(self.data_type))
        self.setSortKey(f"1:{display_name.lower()}")
        if self.data_type == "vector":
            self.setCapabilitiesV2(
                cast(
                    Qgis.BrowserItemCapabilities,
                    Qgis.BrowserItemCapability.Fertile
                    | Qgis.BrowserItemCapability.Collapse,
                )
            )
        else:
            self.setState(Qgis.BrowserItemState.Populated)

    def createChildren(self) -> list:
        """Fetch and return layer and table items contained in a vector file."""
        if self.data_type != "vector" or not self.descriptor_id:
            return []
        try:
            descriptor = get_tenant_file_descriptor(self.descriptor_id)
        except NetworkUnavailableError:
            self.error_signals.connection_lost.emit()
            return [QgsErrorItem(self, "No connection to Rana", self.path())]
        except RanaFetchError as e:
            self.error_signals.fetch_error_occurred.emit(str(e), True)
            return [QgsErrorItem(self, "Failed to load layers", self.path())]
        if not descriptor:
            return []
        metadata = descriptor.get("meta") or {}
        layers = [
            RanaFileLayerDataItem(
                self,
                self.loader,
                self.descriptor_id,
                layer.get("id", ""),
                layer.get("name", ""),
                layer.get("type"),
                self.error_signals,
            )
            for layer in metadata.get("layers", [])
        ]
        tables = [
            RanaTableDataItem(
                self,
                self.loader,
                table_metadata["table_id"],
                table_metadata["table_id"],
            )
            for table_metadata in metadata.get("tables", {}).values()
        ]
        return layers + tables

    def equal(self, other: QgsDataItem | None) -> bool:
        """Compare mutable file metadata when browser children are refreshed."""
        if not isinstance(other, RanaFileDataItem):
            return False
        return (
            super().equal(other)
            and self.file_item.get("descriptor_id")
            == other.file_item.get("descriptor_id")
            and self.file_item.get("data_type") == other.file_item.get("data_type")
            and self.file_item.get("status") == other.file_item.get("status")
        )

    def handleDoubleClick(self) -> bool:
        """Open this file through its single-file workflow."""
        if self.data_type == "scenario":
            self.loader.open_scenario_results(
                OpenScenarioRequest(self.project, self.file_item)
            )
            return True
        if self.data_type not in ("vector", "raster", "threedi_schematisation"):
            return False
        request = (
            OpenSchematisationRequest(self.project, self.file_item)
            if self.data_type == "threedi_schematisation"
            else OpenFileRequest(self.project, self.file_item)
        )
        self.loader.open_items([request])
        return True

    def actions(self, parent) -> list:
        """Return unconnected file context-menu actions."""
        actions = []
        for action in get_file_actions(self.data_type):
            if action is RanaAction.DELETE:
                actions.append(create_separator(parent))
            q_action = QAction(action.value, parent)
            q_action.setIcon(action.icon)
            q_action.setToolTip(get_action_tooltip(action))
            if action is RanaAction.VIEW_FILE_INFO:
                q_action.triggered.connect(lambda: self.show_file_info(parent))
            elif action is RanaAction.START_SIMULATION:
                q_action.triggered.connect(
                    lambda: self.loader.handle_simulation_request_for_latest_revision(
                        self.project,
                        self.file_item,
                        cast(str, self.descriptor_id),
                        self.error_signals,
                        parent,
                        lambda: self.show_revision_history(parent),
                    )
                )
            elif action is RanaAction.SAVE_LOCAL_REVISION:
                q_action.triggered.connect(
                    lambda: self.loader.commit_stored_revision(
                        self.project,
                        self.file_item,
                        cast(str, self.descriptor_id),
                        parent,
                        self.error_signals,
                    )
                )
            elif action is RanaAction.VERSION_HISTORY:
                if self.data_type == "threedi_schematisation":
                    q_action.triggered.connect(
                        lambda: self.show_revision_history(parent)
                    )
                else:
                    q_action.triggered.connect(lambda: self.show_history(parent))
            elif action is RanaAction.DELETE:
                q_action.triggered.connect(lambda: self.delete_file(parent))
            elif action is RanaAction.RENAME:
                q_action.triggered.connect(lambda: self.rename_file(parent))
            elif action is RanaAction.OPEN_IN_BROWSER:
                q_action.triggered.connect(
                    lambda: QDesktopServices.openUrl(
                        QUrl(
                            get_rana_file_url(
                                self.project.get("slug", ""), self.file_item["id"]
                            )
                        )
                    )
                )
            elif action is RanaAction.OPEN_IN_QGIS:
                q_action.triggered.connect(lambda: self.handleDoubleClick())
            elif action is RanaAction.OPEN_WMS:
                q_action.triggered.connect(
                    lambda: self.loader.open_scenario_wms(
                        OpenScenarioWmsRequest(self.project, self.file_item)
                    )
                )
            actions.append(q_action)
        return actions

    def show_history(self, parent) -> None:
        """Open generic history for this file."""
        RanaHistoryDialog(
            self.project_id,
            self.file_item["id"],
            self.error_signals,
            parent,
        ).exec()

    def show_revision_history(self, parent) -> None:
        """Open 3Di revision history for a schematisation file."""
        SchematisationRevisionHistoryDialog(
            cast(str, self.descriptor_id),
            self.project,
            self.file_item,
            self.loader,
            self.error_signals,
            parent,
        ).exec()

    def show_file_info(self, parent) -> None:
        """Fetch current metadata before opening the file information dialog."""
        file_data = get_tenant_project_file(
            self.project_id, {"path": self.file_item["id"]}
        )
        if file_data is None:
            file_data = self.file_item
        dialog_class = (
            SchematisationFileInfoDialog
            if file_data.get("data_type") == "threedi_schematisation"
            else FileInfoDialog
        )
        dialog_class(file_data, self.error_signals, self.loader, parent).exec()

    def delete_file(self, parent) -> None:
        """Confirm and delete this file, then refresh its parent item."""
        if (
            QMessageBox.question(
                parent,
                "Delete file",
                f"Delete '{self.name()}'?",
                QMessageBox.StandardButton.Yes,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return

        with busy_cursor():
            error = self.loader.delete_file(self.project_id, self.file_item["id"])
        if error:
            self.loader.communication.show_error(error, parent=parent)
            return
        parent_item = self.parent()
        if parent_item is not None:
            parent_item.refresh()

    def rename_file(self, parent) -> None:
        """Open a dialog to rename this file."""
        current_name = self.name()

        def submit(name: str) -> str | None:
            with busy_cursor():
                return self.loader.rename_item(
                    self.project_id, self.file_item["id"], name, is_folder=False
                )

        dialog = NameInputDialog(
            "Rename file",
            "New name:",
            current_name,
            submit,
            parent,
        )
        if dialog.exec() == NameInputDialog.DialogCode.Accepted:
            parent_item = self.parent()
            if parent_item is not None:
                parent_item.refresh()


class RanaFileLayerDataItem(QgsDataItem):
    """Leaf item representing a layer within a vector file."""

    def __init__(
        self,
        parent: QgsDataItem,
        loader: Loader,
        descriptor_id: str,
        layer_id: str,
        display_name: str,
        geometry_type: str | None,
        error_signals: ApiErrorSignals,
    ):
        self.loader = loader
        self.descriptor_id = descriptor_id
        self.layer_id = layer_id
        self.geometry_type = geometry_type
        self.error_signals = error_signals
        super().__init__(
            Qgis.BrowserItemType.Custom,
            parent,
            display_name,
            f"{parent.path()}/{layer_id}",
            "Rana",
        )
        self.setIconName(get_file_icon_name((geometry_type or "").lower()))
        self.setState(Qgis.BrowserItemState.Populated)

    def actions(self, parent) -> list:
        """Return the Open in QGIS action."""
        q_action = QAction(RanaAction.OPEN_IN_QGIS.value, parent)
        q_action.triggered.connect(lambda: self.handleDoubleClick())
        return [q_action]

    def handleDoubleClick(self) -> bool:
        """Download the parent file and open this single layer."""

        file_item = self.parent()
        if not isinstance(file_item, RanaFileDataItem):
            return False

        self.loader.open_items(
            [
                OpenVectorFileRequest(
                    project=file_item.project,
                    file_item=file_item.file_item,
                    children=(VectorLayerRef(name=self.name(), id=self.layer_id),),
                )
            ]
        )
        return True
