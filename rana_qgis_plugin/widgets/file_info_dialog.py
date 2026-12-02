"""Dialog and section widgets for viewing Rana file metadata."""

from typing import TYPE_CHECKING

from qgis.gui import QgsCollapsibleGroupBox
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QPixmap, QStandardItem, QStandardItemModel
from qgis.PyQt.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableView,
    QVBoxLayout,
    QWidget,
)
from threedi_api_client.openapi import ApiException

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.network_manager import NetworkUnavailableError
from rana_qgis_plugin.simulation.threedi_calls import ThreediCalls
from rana_qgis_plugin.utils.api import (
    RanaFetchError,
    get_tenant_file_descriptor,
    get_threedi_schematisation,
)
from rana_qgis_plugin.utils.generic import get_file_icon_name, get_threedi_api
from rana_qgis_plugin.widgets.file_info_models import (
    FieldValue,
    GeneralInfo,
    InfoSection,
    RelatedFile,
    SchematisationFileInfoModel,
    get_file_info_model_class,
)
from rana_qgis_plugin.widgets.info_dialog import InfoDialog
from rana_qgis_plugin.widgets.utils_icons import get_icon_from_theme_as_pixmap

if TYPE_CHECKING:
    from rana_qgis_plugin.loader import Loader


class GeneralInfoWidget(QWidget):
    """Render the distinct General section layout."""

    def __init__(self, communication, parent=None):
        super().__init__(parent)
        self.communication = communication
        self.labels = {}
        self.setLayout(QVBoxLayout(self))
        self.setup_ui()

    def setup_ui(self):
        rows = [
            ["file_icon", "filename", "size"],
            ["user_icon", "user", "msg", "modified"],
        ]
        for row in rows:
            row_layout = QHBoxLayout()
            for i, item in enumerate(row):
                if i == (len(row) - 1):
                    row_layout.addStretch()
                self.labels[item] = QLabel(item)
                row_layout.addWidget(self.labels[item])
            self.layout().addLayout(row_layout)

    def set_general_info(self, info: GeneralInfo):
        """Update stable labels from General data."""
        fields = {
            "filename": info.filename,
            "size": info.size,
            "user": info.user,
            "msg": info.message,
            "modified": info.last_modified,
        }
        self.labels["file_icon"].setPixmap(
            get_icon_from_theme_as_pixmap(get_file_icon_name(info.icon_name))
        )
        for key, field in fields.items():
            update_label(self.labels[key], field)

    def set_avatar(self, avatar: QPixmap | None) -> None:
        """Set the author avatar without fetching it synchronously."""
        pixmap = avatar if avatar is not None else QPixmap()
        self.labels["user_icon"].setPixmap(pixmap)


class MoreInfoWidget(QWidget):
    """Render More Information rows without recreating the widget."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.labels = {}
        self.setLayout(QFormLayout(self))

    def update_section(self, section: InfoSection):
        """Update existing labels and add only previously unseen fields."""
        for row in section.rows:
            if row.key not in self.labels:
                self.labels[row.key] = QLabel()
                self.layout().addRow(row.key, self.labels[row.key])
            update_label(self.labels[row.key], row.value)


class RelatedFilesWidget(QWidget):
    """Render the schematisation related-files table."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.table = QTableView(self)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.model = QStandardItemModel(0, 3, self.table)
        self.model.setHorizontalHeaderLabels(["Name", "Type", "Size"])
        self.table.setModel(self.model)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setStretchLastSection(False)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setSizeAdjustPolicy(QTableView.SizeAdjustPolicy.AdjustToContents)
        layout = QVBoxLayout(self)
        layout.addWidget(self.table)

    def update_related_files(self, related_files: list[RelatedFile]):
        """Replace table rows while keeping the table and model stable."""
        self.model.removeRows(0, self.model.rowCount())
        for related_file in related_files:
            self.model.appendRow(
                [
                    make_item(related_file.name),
                    make_item(related_file.data_type),
                    make_item(related_file.size),
                ]
            )
        self.table.resizeRowsToContents()
        height = self.table.horizontalHeader().height()
        height += sum(self.table.rowHeight(row) for row in range(self.model.rowCount()))
        self.table.setMinimumHeight(height + 10)
        self.table.setMaximumHeight(height + 10)


class FileInfoDialog(InfoDialog):
    """Display read-only metadata for one Rana file."""

    def __init__(
        self,
        file_data: dict,
        error_signals: ApiErrorSignals,
        loader: "Loader",
        parent=None,
    ):
        self.file_data = file_data
        super().__init__(
            error_signals,
            loader,
            f"File information - {file_data.get('id', '')}",
            parent,
        )
        self.loader.avatar_updated.connect(self._on_avatar_updated)

    def setup_boxes(self) -> list[QWidget]:
        """Create the General, More information and Related files boxes."""
        self.general_box = QgsCollapsibleGroupBox("General")
        self.general_widget = GeneralInfoWidget(self.general_box)
        QVBoxLayout(self.general_box).addWidget(self.general_widget)
        self.more_box = QgsCollapsibleGroupBox("More information")
        self.more_widget = MoreInfoWidget(self.more_box)
        QVBoxLayout(self.more_box).addWidget(self.more_widget)
        self.files_box = QgsCollapsibleGroupBox("Related files")
        self.files_widget = RelatedFilesWidget(self.files_box)
        QVBoxLayout(self.files_box).addWidget(self.files_widget)
        return [self.general_box, self.more_box, self.files_box]

    def fetch_descriptor(self):
        """Fetch the descriptor, or return None after reporting the failure."""
        try:
            return get_tenant_file_descriptor(self.file_data["descriptor_id"])
        except NetworkUnavailableError:
            self.error_signals.connection_lost.emit()
            self.show_error("No connection to Rana")
        except RanaFetchError as error:
            self.error_signals.fetch_error_occurred.emit(str(error), False)
            self.show_error(f"Failed to load file information: {error}")
        return None

    def fetch(self):
        """Fetch the descriptor and build the file info model."""
        descriptor = self.fetch_descriptor()
        if descriptor is None:
            return None
        model_class = get_file_info_model_class(self.file_data.get("data_type", ""))
        return model_class(descriptor, self.file_data)

    def populate(self, model) -> None:
        general_info = model.get_general_info()
        avatar = (
            self.loader.get_avatar_for_user(general_info.avatar_user)
            if general_info.avatar_user
            else None
        )
        self.general_widget.set_general_info(general_info)
        self.general_widget.set_avatar(avatar)
        self.more_widget.update_section(model.get_more_section())
        related_files = model.get_related_files()
        self.files_widget.update_related_files(related_files)
        self.files_box.setVisible(bool(related_files))

    def _on_avatar_updated(self, user_id: str, avatar: QPixmap) -> None:
        user = self.file_data.get("user")
        if user and str(user.get("id")) == user_id:
            self.general_widget.labels["user_icon"].setPixmap(avatar)


class SchematisationFileInfoDialog(FileInfoDialog):
    """Display schematisation metadata with its additional API resources."""

    def fetch(self):
        """Fetch descriptor, schematisation, and model independently."""
        descriptor = self.fetch_descriptor()
        if descriptor is None:
            return None
        schematisation = None
        try:
            schematisation = get_threedi_schematisation(self.file_data["descriptor_id"])
        except NetworkUnavailableError:
            self.error_signals.connection_lost.emit()
            self.show_error("No connection to Rana while loading schematisation")
        except RanaFetchError as error:
            self.error_signals.fetch_error_occurred.emit(str(error), False)
            self.show_error("Failed to load schematisation details")
        threedi_model = None
        revision = (schematisation or {}).get("latest_revision") or {}
        api = get_threedi_api()
        if api is not None and revision.get("has_threedimodel"):
            try:
                assert schematisation is not None
                models = ThreediCalls(api).fetch_schematisation_revision_3di_models(
                    schematisation["schematisation"]["id"], revision["id"]
                )
                threedi_model = next(
                    (
                        model
                        for model in models
                        if model.is_valid and not model.disabled
                    ),
                    None,
                )
            except ApiException as e:
                self.error_signals.fetch_error_occurred.emit(str(e), False)
                self.show_error("Failed to load HCC model details")

        return SchematisationFileInfoModel(
            descriptor,
            file_data=self.file_data,
            schematisation_data=schematisation,
            threedi_model_data=threedi_model,
        )


def update_label(label: QLabel, field: FieldValue):
    """Update a label from a safe model field."""
    label.setText("N/A" if field.value is None else str(field.value))
    label.setStyleSheet("color: red;" if field.error else "")
    label.setToolTip(field.error_msg if field.error else "")


def make_item(field: FieldValue) -> QStandardItem:
    """Create a table item from a safe model field."""
    return QStandardItem("N/A" if field.value is None else str(field.value))
