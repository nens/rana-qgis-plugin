"""Widgets for viewing Rana publication information."""

from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from rana_qgis_plugin.widgets.info_dialog import update_label
from rana_qgis_plugin.widgets.publication_info_models import PublicationGeneralInfo


class PublicationGeneralWidget(QWidget):
    """Render the basic General fields of a publication."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.labels: dict[str, QLabel] = {}
        self.setLayout(QVBoxLayout(self))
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
        update_label(self.labels["creator"], info.creator)
        update_label(self.labels["updated"], info.updated)

    def set_avatar(self, avatar: QPixmap | None) -> None:
        """Set the creator avatar without fetching it synchronously."""
        pixmap = avatar if avatar is not None else QPixmap()
        self.labels["user_icon"].setPixmap(pixmap)
