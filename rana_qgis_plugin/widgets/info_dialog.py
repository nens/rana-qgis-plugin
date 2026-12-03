"""Generic read-only information dialog with a refresh button."""

from typing import TYPE_CHECKING

from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QPixmap, QShowEvent, QStandardItem
from qgis.PyQt.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.widgets.info_models import FieldValue

if TYPE_CHECKING:
    from rana_qgis_plugin.loader import Loader


class InfoDialog(QDialog):
    """Scroll area of boxes, a Refresh button and an error label.

    Subclasses must set their own attributes before calling ``super().__init__``,
    because ``setup_boxes()`` and ``refresh()`` run from the base constructor.
    """

    def __init__(
        self,
        error_signals: ApiErrorSignals,
        loader: "Loader",
        title: str,
        parent=None,
    ):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.error_signals = error_signals
        self.loader = loader
        self.setWindowTitle(title)
        self.setup_ui()
        self.loader.avatar_updated.connect(self.on_avatar_updated)
        self.refresh()

    def setup_boxes(self) -> list[QWidget]:
        """Create the section boxes, keep them as attributes and return them in order."""
        raise NotImplementedError

    def fetch(self):
        """Return the model to show, or None if loading failed.

        Must report failures itself (error_signals and show_error). A subclass may
        call show_error for a partial failure and still return a model.
        """
        raise NotImplementedError

    def populate(self, model) -> None:
        """Show the model in the section boxes."""
        raise NotImplementedError

    def setup_ui(self):
        """Create the scroll area with the section boxes and the dialog controls."""
        self._container = QWidget()
        container_layout = QVBoxLayout(self._container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        for box in self.setup_boxes():
            container_layout.addWidget(box)
        container_layout.addStretch()
        self._scroll_area = QScrollArea()
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setWidget(self._container)

        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        self.error_label = QLabel()
        self.error_label.setStyleSheet("color: red;")
        self.error_label.hide()
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.refresh_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self._scroll_area)
        layout.addWidget(self.error_label)
        layout.addLayout(buttons)

    def refresh(self):
        """Fetch the model and update all section widgets."""
        self.error_label.hide()
        self.refresh_button.setEnabled(False)
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                model = self.fetch()
            finally:
                QApplication.restoreOverrideCursor()
            if model is not None:
                self.populate(model)
        finally:
            self.refresh_button.setEnabled(True)
        if self.isVisible():
            QTimer.singleShot(0, self._fit_to_content)

    def on_avatar_updated(self, user_id: str, avatar: QPixmap) -> None:
        """Show a fetched user avatar. Subclasses override this to display avatars."""

    def done(self, result: int) -> None:
        """Stop receiving avatar updates before the dialog closes."""
        try:
            self.loader.avatar_updated.disconnect(self.on_avatar_updated)
        except (TypeError, RuntimeError):
            pass
        super().done(result)

    def _fit_to_content(self):
        """Resize the dialog to show all content without scrolling.

        Uses the vertical scrollbar's overflow (how many pixels are hidden)
        to determine the extra height needed, and the container's natural
        sizeHint for the preferred width (before setWidgetResizable squeezes it).
        """
        vbar = self._scroll_area.verticalScrollBar()
        overflow_h = vbar.maximum()

        margins = self.layout().contentsMargins()
        natural_w = (
            self._container.sizeHint().width() + margins.left() + margins.right() + 4
        )
        target_h = self.height() + overflow_h
        target_w = max(self.width(), natural_w)

        if screen := self.screen():
            avail = screen.availableGeometry()
            target_w = min(target_w, int(avail.width() * 0.85))
            target_h = min(target_h, int(avail.height() * 0.85))

        self.resize(target_w, target_h)

    def show_error(self, message: str):
        """Display an error while keeping refresh available."""
        self.error_label.setText(message)
        self.error_label.show()

    def showEvent(self, event: QShowEvent):
        """Resize to content after the first layout pass completes."""
        super().showEvent(event)
        QTimer.singleShot(0, self._fit_to_content)


def update_label(label: QLabel, field: FieldValue, style: str = ""):
    """Update a label from a safe model field.

    ``style`` is a stylesheet fragment that is kept on the label. It must go
    through the stylesheet, as a font set with ``setFont`` is overridden by the
    application-wide font stylesheet that QGIS applies.
    """
    label.setText("N/A" if field.value is None else str(field.value))
    label.setStyleSheet(style + ("color: red;" if field.error else ""))
    label.setToolTip(field.error_msg if field.error else "")


def make_item(field: FieldValue) -> QStandardItem:
    """Create a table item from a safe model field."""
    return QStandardItem("N/A" if field.value is None else str(field.value))
