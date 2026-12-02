from unittest.mock import MagicMock

from qgis.PyQt.QtWidgets import QLabel, QWidget

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.widgets.info_dialog import InfoDialog, update_label
from rana_qgis_plugin.widgets.info_models import FieldValue


class StubInfoDialog(InfoDialog):
    def __init__(self, models, error=None):
        self.models = list(models)
        self.error = error
        self.populated = []
        self.button_enabled_during_fetch = None
        super().__init__(ApiErrorSignals(), MagicMock(), "Stub")

    def setup_boxes(self):
        return [QWidget()]

    def fetch(self):
        self.button_enabled_during_fetch = self.refresh_button.isEnabled()
        if self.error:
            self.show_error(self.error)
        return self.models.pop(0)

    def populate(self, model):
        self.populated.append(model)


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
