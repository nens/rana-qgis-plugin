from unittest.mock import MagicMock, patch

import pytest

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.network_manager import NetworkUnavailableError
from rana_qgis_plugin.utils.api import RanaFetchError
from rana_qgis_plugin.widgets import file_info_dialog
from rana_qgis_plugin.widgets.file_info_dialog import (
    FileInfoDialog,
    SchematisationFileInfoDialog,
)

FILE_DATA = {
    "id": "folder/model.gpkg",
    "descriptor_id": "desc-1",
    "data_type": "vector",
    "size": 1024,
}
SCHEMATISATION_DATA = {**FILE_DATA, "data_type": "threedi_schematisation"}


@pytest.fixture
def signals():
    return ApiErrorSignals()


@pytest.fixture
def loader():
    return MagicMock()


def fetch_error(status=500):
    return RanaFetchError("boom", "url", {}, status)


def test_file_dialog_populates_general_box(qgis_application, signals, loader):
    with patch.object(
        file_info_dialog, "get_tenant_file_descriptor", return_value={}
    ) as get_descriptor:
        dialog = FileInfoDialog(FILE_DATA, signals, loader)
    get_descriptor.assert_called_once_with("desc-1")
    assert dialog.windowTitle() == "File information - folder/model.gpkg"
    assert dialog.error_label.isHidden()
    assert dialog.general_widget.labels["filename"].text() == "model.gpkg"
    assert dialog.refresh_button.isEnabled()


def test_file_dialog_descriptor_failure_shows_error(qgis_application, signals, loader):
    received = []
    signals.fetch_error_occurred.connect(lambda msg, flag: received.append((msg, flag)))
    error = fetch_error()
    with patch.object(
        file_info_dialog, "get_tenant_file_descriptor", side_effect=error
    ):
        dialog = FileInfoDialog(FILE_DATA, signals, loader)
    assert dialog.error_label.text().startswith("Failed to load file information")
    assert not dialog.error_label.isHidden()
    assert received == [(str(error), False)]
    assert dialog.refresh_button.isEnabled()


def test_file_dialog_no_connection(qgis_application, signals, loader):
    lost = []
    signals.connection_lost.connect(lambda: lost.append(True))
    with patch.object(
        file_info_dialog,
        "get_tenant_file_descriptor",
        side_effect=NetworkUnavailableError(),
    ):
        dialog = FileInfoDialog(FILE_DATA, signals, loader)
    assert dialog.error_label.text() == "No connection to Rana"
    assert lost == [True]


def test_file_dialog_refresh_clears_error_after_recovery(
    qgis_application, signals, loader
):
    with patch.object(
        file_info_dialog,
        "get_tenant_file_descriptor",
        side_effect=[fetch_error(), {}],
    ):
        dialog = FileInfoDialog(FILE_DATA, signals, loader)
        assert not dialog.error_label.isHidden()
        dialog.refresh_button.click()
    assert dialog.error_label.isHidden()


def test_schematisation_dialog_schematisation_failure_still_populates(
    qgis_application, signals, loader
):
    with (
        patch.object(file_info_dialog, "get_tenant_file_descriptor", return_value={}),
        patch.object(
            file_info_dialog, "get_threedi_schematisation", side_effect=fetch_error()
        ),
        patch.object(file_info_dialog, "get_threedi_api", return_value=None),
    ):
        dialog = SchematisationFileInfoDialog(SCHEMATISATION_DATA, signals, loader)
    assert dialog.error_label.text() == "Failed to load schematisation details"
    assert dialog.general_widget.labels["filename"].text() == "model.gpkg"
    assert dialog.refresh_button.isEnabled()


def test_schematisation_dialog_descriptor_failure_aborts(
    qgis_application, signals, loader
):
    with (
        patch.object(
            file_info_dialog, "get_tenant_file_descriptor", side_effect=fetch_error()
        ),
        patch.object(file_info_dialog, "get_threedi_schematisation") as get_schem,
    ):
        dialog = SchematisationFileInfoDialog(SCHEMATISATION_DATA, signals, loader)
    get_schem.assert_not_called()
    assert dialog.error_label.text().startswith("Failed to load file information")
