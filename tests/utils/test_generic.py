import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import rana_qgis_plugin.utils.generic as utils


@pytest.mark.parametrize(
    "input_bytes, expected_output",
    [
        (0, "0 Byte"),
        (1, "1.0 Bytes"),
        (1023, "1023.0 Bytes"),
        (1024, "1.0 KB"),
        (2048, "2.0 KB"),
        (1048576, "1.0 MB"),
        (1073741824, "1.0 GB"),
        (pow(1024, 4), "1.0 TB"),  # 1 Terabyte
        (123456789, "117.74 MB"),
    ],
)
def test_display_bytes(input_bytes, expected_output):
    assert utils.display_bytes(input_bytes) == expected_output


@pytest.mark.parametrize(
    "url",
    [
        "/tenant/something/project",
        "/tenant/something/project/somethingelse",
        "/tenant/something/project/somethingelse/file.txt",
    ],
)
def test_parse_url_no_query(url):
    # ensure the correct elements are extracted from the path
    path_params, query_params = utils.parse_url(url)
    assert path_params == {"tenant_id": "tenant", "project_id": "project"}


def test_parse_url_with_query():
    # just ensure that query_parmas are returned, no need to test urllib
    url = "/tenant/something/project?param1=value1"
    path_params, query_params = utils.parse_url(url)
    assert query_params == {"param1": ["value1"]}


def test_table_icon_uses_native_qgis_table_layer_icon():
    assert utils.get_file_icon_name("table") == "mIconTableLayer.svg"


@patch("rana_qgis_plugin.utils.generic.QgsProject")
def test_has_layer_loaded_from_dir_no_layers(mock_qgs_project, tmp_path):
    mock_qgs_project.instance.return_value.mapLayers.return_value = {}
    assert utils.has_layers_loaded_from_dir(str(tmp_path)) is False


@pytest.mark.parametrize(
    "check_dir,expected_result", [("gpkg", True), ("other", False)]
)
@pytest.mark.parametrize("layer_suffix", ["", "|layername=connection_node"])
@patch("rana_qgis_plugin.utils.generic.QgsProject")
def test_has_layer_loaded_from_dir(
    mock_qgs_project, tmp_path, layer_suffix: str, check_dir: str, expected_result: bool
):
    gpkg = tmp_path / "gpkg" / "schematisation.gpkg"
    gpkg.parent.mkdir(parents=True, exist_ok=True)
    gpkg.touch()
    layer = MagicMock()
    layer.source.return_value = str(gpkg) + layer_suffix
    mock_qgs_project.instance.return_value.mapLayers.return_value = {"l1": layer}
    target_dir = tmp_path / check_dir
    assert utils.has_layers_loaded_from_dir(str(target_dir)) is expected_result


def test_busy_cursor_sets_and_restores_override_cursor():
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QApplication

    assert QApplication.overrideCursor() is None
    with utils.busy_cursor():
        assert QApplication.overrideCursor().shape() == Qt.CursorShape.WaitCursor
    assert QApplication.overrideCursor() is None


def test_busy_cursor_restores_cursor_on_exception():
    from qgis.PyQt.QtWidgets import QApplication

    with pytest.raises(RuntimeError):
        with utils.busy_cursor():
            raise RuntimeError("boom")
    assert QApplication.overrideCursor() is None
