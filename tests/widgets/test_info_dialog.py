import pytest
from qgis.PyQt.QtCore import QObject, pyqtSignal
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import QApplication, QLabel, QWidget

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.widgets.info_dialog import InfoDialog, update_label
from rana_qgis_plugin.widgets.info_models import FieldValue


class StubLoader(QObject):
    """Loader stand-in exposing only the real avatar signal."""

    avatar_updated = pyqtSignal(str, QPixmap)


class StubInfoDialog(InfoDialog):
    def __init__(self, models, error=None, loader=None):
        self.models = list(models)
        self.error = error
        self.raises = None
        self.populated = []
        self.avatars = []
        self.button_enabled_during_fetch = None
        self.cursor_during_fetch = None
        super().__init__(ApiErrorSignals(), loader or StubLoader(), "Stub")

    def setup_boxes(self):
        return [QWidget()]

    def fetch(self):
        self.button_enabled_during_fetch = self.refresh_button.isEnabled()
        self.cursor_during_fetch = QApplication.overrideCursor()
        if self.raises:
            raise self.raises
        if self.error:
            self.show_error(self.error)
        return self.models.pop(0)

    def populate(self, model):
        self.populated.append(model)

    def on_avatar_updated(self, user_id, avatar):
        self.avatars.append(user_id)


def test_refresh_populates_model_and_reenables_button(qgis_application):
    dialog = StubInfoDialog(["a", "b"])
    assert dialog.populated == ["a"]
    assert dialog.button_enabled_during_fetch is False
    assert dialog.refresh_button.isEnabled()

    dialog.refresh_button.click()
    assert dialog.populated == ["a", "b"]


def test_refresh_without_model_skips_populate_and_keeps_refresh_enabled(
    qgis_application,
):
    dialog = StubInfoDialog([None], error="boom")
    assert dialog.populated == []
    assert dialog.error_label.text() == "boom"
    assert not dialog.error_label.isHidden()
    assert dialog.refresh_button.isEnabled()


def test_partial_error_is_shown_and_model_still_populated(qgis_application):
    dialog = StubInfoDialog(["a"], error="partial")
    assert dialog.populated == ["a"]
    assert not dialog.error_label.isHidden()


def test_refresh_hides_previous_error(qgis_application):
    dialog = StubInfoDialog([None, "a"], error="boom")
    dialog.error = None
    dialog.refresh()
    assert dialog.error_label.isHidden()
    assert dialog.populated == ["a"]


def test_fetch_runs_with_wait_cursor_which_is_then_restored(qgis_application):
    dialog = StubInfoDialog(["a"])
    assert dialog.cursor_during_fetch is not None
    assert QApplication.overrideCursor() is None


def test_refresh_restores_cursor_and_button_when_fetch_raises(qgis_application):
    dialog = StubInfoDialog(["a"])
    dialog.raises = RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        dialog.refresh()

    assert QApplication.overrideCursor() is None
    assert dialog.refresh_button.isEnabled()


def test_done_stops_avatar_updates_reaching_dialog(qgis_application):
    loader = StubLoader()
    dialog = StubInfoDialog([None], loader=loader)
    loader.avatar_updated.emit("u1", QPixmap(4, 4))
    assert dialog.avatars == ["u1"]

    dialog.done(0)
    loader.avatar_updated.emit("u2", QPixmap(4, 4))

    assert dialog.avatars == ["u1"]


def test_done_twice_does_not_fail(qgis_application):
    dialog = StubInfoDialog([None], loader=StubLoader())
    dialog.done(0)
    dialog.done(0)


def test_update_label_renders_missing_field_as_red_na(qgis_application):
    label = QLabel()
    update_label(label, FieldValue(None, True, "Missing key: name"))

    assert label.text() == "N/A"
    assert label.styleSheet() == "color: red;"
    assert label.toolTip() == "Missing key: name"


def test_update_label_keeps_extra_style_next_to_error_color(qgis_application):
    label = QLabel()

    update_label(label, FieldValue("x"), "font-weight: bold;")
    assert label.styleSheet() == "font-weight: bold;"

    update_label(label, FieldValue(None, True, "missing"), "font-weight: bold;")
    assert label.styleSheet() == "font-weight: bold;color: red;"
