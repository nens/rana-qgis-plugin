"""Widgets for viewing Rana publication information."""

import re

import mistune
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QPixmap
from qgis.PyQt.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from rana_qgis_plugin.icons import dir_icon
from rana_qgis_plugin.network_manager import NetworkUnavailableError
from rana_qgis_plugin.utils.api import (
    RanaFetchError,
    get_publication_details,
    get_publication_version_details,
    get_publication_version_files,
)
from rana_qgis_plugin.utils.generic import get_file_icon_name
from rana_qgis_plugin.widgets.info_dialog import InfoDialog, update_label
from rana_qgis_plugin.widgets.info_models import FieldValue
from rana_qgis_plugin.widgets.publication_info_models import (
    MapNode,
    PublicationGeneralInfo,
    PublicationInfoModel,
)

INITIAL_WIDTH = 500


class PublicationGeneralWidget(QWidget):
    """Render the basic General fields of a publication."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.labels: dict[str, QLabel] = {}
        self.setLayout(QVBoxLayout(self))
        self.layout().setContentsMargins(0, 0, 0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.setup_ui()

    def setup_ui(self):
        self.labels["name"] = QLabel()
        self.labels["name"].setStyleSheet("font-weight: bold;")
        self.labels["name"].setWordWrap(True)
        self.layout().addWidget(self.labels["name"])

        created_row = QHBoxLayout()
        created_row.addWidget(QLabel("Created:"))
        self.labels["created"] = QLabel()
        created_row.addWidget(self.labels["created"])
        created_row.addStretch()
        self.layout().addLayout(created_row)

        self.labels["description"] = QLabel()
        self.labels["description"].setWordWrap(True)
        self.labels["description"].setTextFormat(Qt.TextFormat.RichText)
        self.labels["description"].setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction
        )
        self.labels["description"].linkActivated.connect(
            lambda url: QDesktopServices.openUrl(QUrl(url))
        )
        self.layout().addWidget(self.labels["description"])

        creator_row = QHBoxLayout()
        self.labels["user_icon"] = QLabel()
        creator_row.addWidget(self.labels["user_icon"])
        self.labels["creator"] = QLabel()
        creator_row.addWidget(self.labels["creator"])
        creator_row.addStretch()
        self.layout().addLayout(creator_row)

        updated_row = QHBoxLayout()
        updated_row.addWidget(QLabel("Updated:"))
        self.labels["updated"] = QLabel()
        updated_row.addWidget(self.labels["updated"])
        updated_row.addStretch()
        self.layout().addLayout(updated_row)

    def set_general_info(self, info: PublicationGeneralInfo):
        """Update the labels from General data."""
        update_label(self.labels["name"], info.name)
        update_label(self.labels["created"], info.created)
        description = info.description
        if not description.value:
            description = FieldValue(
                None,
                True,
                description.error_msg or "Missing description",
            )
        update_label(self.labels["description"], description)
        if description.value is not None:
            description_with_links = re.sub(
                r'(?<!\()(?P<url>https?://[^\s<>()"]+)',
                lambda match: f"[{match.group('url')}]({match.group('url')})",
                str(description.value),
            )
            self.labels["description"].setText(mistune.html(description_with_links))
        update_label(self.labels["creator"], info.creator)
        update_label(self.labels["updated"], info.updated)

    def set_avatar(self, avatar: QPixmap | None) -> None:
        """Set the creator avatar without fetching it synchronously."""
        pixmap = avatar if avatar is not None else QPixmap()
        self.labels["user_icon"].setPixmap(pixmap)


class PublicationMapsWidget(QWidget):
    """Render the maps, folders, and layers in a publication version."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.status_label = QLabel()
        self.status_label.hide()
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Name", "Type"])
        self.tree.setEditTriggers(QTreeWidget.EditTrigger.NoEditTriggers)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        self.tree.setSizeAdjustPolicy(QTreeWidget.SizeAdjustPolicy.AdjustToContents)
        self.tree.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.status_label)
        layout.addWidget(self.tree, 1)

    def set_map_tree(
        self,
        nodes: list[MapNode],
        version_available: bool = True,
        maps_failed: bool = False,
    ) -> None:
        """Display a map tree or its applicable empty state."""
        self.tree.clear()
        self.status_label.clear()
        self.status_label.hide()
        self.tree.hide()
        if maps_failed:
            self.status_label.setText("Maps could not be loaded")
            self.status_label.show()
            return
        if not version_available:
            self.status_label.setText("No published version")
            self.status_label.show()
            return
        for node in nodes:
            self._add_node(None, node)
        self.tree.expandAll()
        if nodes:
            self.tree.show()

    def _add_node(self, parent: QTreeWidgetItem | None, node: MapNode) -> None:
        item = QTreeWidgetItem(parent or self.tree)
        item.setText(0, node.name)
        item.setText(1, node.data_type or self._display_type(node))
        if node.kind == "map":
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
            item.setIcon(0, QgsApplication.getThemeIcon("mLayoutItemMap.svg"))
        elif node.kind == "folder":
            item.setIcon(0, dir_icon)
        elif node.file_missing:
            item.setIcon(0, QgsApplication.getThemeIcon("mIconWarning.svg"))
        else:
            item.setIcon(
                0, QgsApplication.getThemeIcon(get_file_icon_name(node.data_type))
            )
        if node.file_missing:
            item.setText(1, "File not found")
            item.setToolTip(0, "File not found")
        for child in node.children or []:
            self._add_node(item, child)

    @staticmethod
    def _display_type(node: MapNode) -> str:
        return {"map": "Map", "folder": "Folder", "layer": "Layer"}[node.kind]


class PublicationInfoDialog(InfoDialog):
    """Display general publication details and its published maps."""

    def __init__(self, publication, project, error_signals, loader, parent=None):
        self.publication = publication
        self.project = project
        self.creator_id: str | None = None
        self.general_widget = None
        self.maps_widget = None
        super().__init__(error_signals, loader, "Publication information", parent)
        # Wrapped text gives a tiny size hint; start at a readable width (not a minimum).
        self.resize(INITIAL_WIDTH, self.height())
        self.loader.avatar_updated.connect(self.on_avatar_updated)

    def setup_boxes(self) -> list[QWidget]:
        """Create the General and Maps sections."""
        self.general_widget = PublicationGeneralWidget()
        self.maps_widget = PublicationMapsWidget()
        return [self.general_widget, self.maps_widget]

    def setup_ui(self):
        """Let the Maps section take the spare height instead of a trailing spacer."""
        super().setup_ui()
        layout = self._container.layout()
        last = layout.itemAt(layout.count() - 1)
        if last.spacerItem() is not None:
            layout.takeAt(layout.count() - 1)

    def fetch(self):
        """Fetch publication details and its latest version's maps."""
        publication_id = self.publication["id"]
        try:
            publication = get_publication_details(publication_id)
        except NetworkUnavailableError:
            self.error_signals.connection_lost.emit()
            self.show_error("No connection to Rana")
            return None
        except RanaFetchError as error:
            self.error_signals.fetch_error_occurred.emit(str(error), False)
            self.show_error(f"Failed to load publication information: {error}")
            return None

        try:
            try:
                version = get_publication_version_details(publication_id, latest=True)
            except RanaFetchError as error:
                if error.status_code != 404:
                    raise
                return PublicationInfoModel(publication, None, {})
            files = get_publication_version_files(publication_id, version["version"])
            files_by_id = {item["file"]["id"]: item["file"] for item in files["items"]}
        except NetworkUnavailableError:
            self.error_signals.connection_lost.emit()
            self.show_error("No connection to Rana while loading maps")
            return PublicationInfoModel(publication, None, {}, maps_failed=True)
        except RanaFetchError as error:
            self.error_signals.fetch_error_occurred.emit(str(error), False)
            self.show_error("Failed to load publication maps")
            return PublicationInfoModel(publication, None, {}, maps_failed=True)
        return PublicationInfoModel(publication, version, files_by_id)

    def populate(self, model: PublicationInfoModel) -> None:
        """Populate both sections from a publication information model."""
        assert self.general_widget is not None
        assert self.maps_widget is not None
        general_info = model.get_general_info()
        creator = general_info.avatar_user
        self.creator_id = str(creator["id"]) if creator else None
        self.general_widget.set_general_info(general_info)
        self.general_widget.set_avatar(
            self.loader.get_avatar_for_user(creator) if creator else None
        )
        self.maps_widget.set_map_tree(
            model.get_map_tree(),
            version_available=model.version is not None,
            maps_failed=model.maps_failed,
        )
        has_rows = self.maps_widget.tree.topLevelItemCount() > 0
        self.maps_widget.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Expanding if has_rows else QSizePolicy.Policy.Maximum,
        )
        self._container.layout().setStretchFactor(self.maps_widget, int(has_rows))

    def on_avatar_updated(self, user_id: str, avatar: QPixmap) -> None:
        """Show the creator's avatar once it has been fetched."""
        if self.general_widget is not None and user_id == self.creator_id:
            self.general_widget.set_avatar(avatar)
