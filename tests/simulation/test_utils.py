import inspect
from unittest.mock import MagicMock, patch

import pytest

from rana_qgis_plugin.simulation.utils import (
    download_required_files,
    handle_csv_header,
    load_local_schematisation,
)


def make_editor(load):
    editor = MagicMock()
    editor.load_schematisation = load
    return editor


def load_with_editor(load, **kwargs):
    communication = MagicMock()
    local_schematisation = MagicMock()
    local_schematisation.schematisation_db_filepath = "/tmp/model.gpkg"
    with patch(
        "rana_qgis_plugin.simulation.utils.get_plugin_instance",
        return_value=make_editor(load),
    ):
        result = load_local_schematisation(
            communication, local_schematisation, **kwargs
        )
    return result, communication


def test_load_local_schematisation_passes_all_supported_arguments():
    load = MagicMock(return_value="Canonical name")
    load.__signature__ = inspect.Signature(
        [
            inspect.Parameter("model_gpkg", inspect.Parameter.POSITIONAL_OR_KEYWORD),
            inspect.Parameter("parents", inspect.Parameter.POSITIONAL_OR_KEYWORD),
            inspect.Parameter("group_name", inspect.Parameter.POSITIONAL_OR_KEYWORD),
            inspect.Parameter("group_index", inspect.Parameter.POSITIONAL_OR_KEYWORD),
        ]
    )

    result, communication = load_with_editor(
        load, parents=["Project"], group_name="Canonical name", group_index=2
    )

    assert result == "Canonical name"
    load.assert_called_once_with(
        "/tmp/model.gpkg",
        parents=["Project"],
        group_name="Canonical name",
        group_index=2,
    )
    communication.show_warn.assert_not_called()


def test_load_local_schematisation_warns_and_omits_unsupported_group_index_and_name():
    calls = []

    def load(model_gpkg=None, parents=None):
        calls.append((model_gpkg, parents))
        return "Legacy name"

    result, communication = load_with_editor(
        load, parents=["Project"], group_name="Canonical name", group_index=2
    )

    assert result == "Legacy name"
    assert calls == [("/tmp/model.gpkg", ["Project"])]
    communication.show_warn.assert_called_once()


def test_load_local_schematisation_omits_group_index_when_none():
    calls = []

    def load(model_gpkg=None, parents=None, group_name=None, group_index=None):
        calls.append({"parents": parents, "group_index": group_index})
        return "Name"

    load_with_editor(load, parents=["Project"], group_name="Name")

    assert calls == [{"parents": ["Project"], "group_index": None}]


def test_load_local_schematisation_warns_for_legacy_editor_without_parents():
    calls = []

    def load(model_gpkg=None):
        calls.append(model_gpkg)
        return "Legacy name"

    result, communication = load_with_editor(
        load, parents=["Project"], group_name="Canonical name", group_index=2
    )

    assert result == "Legacy name"
    assert calls == ["/tmp/model.gpkg"]
    communication.show_warn.assert_called_once()


def test_load_local_schematisation_propagates_editor_type_error():
    def load(model_gpkg=None, parents=None):
        raise TypeError("invalid layer state")

    with pytest.raises(TypeError, match="invalid layer state"):
        load_with_editor(load, parents=["Project"])


def test_download_required_files_removes_revision_directory_on_failure(tmp_path):
    local = MagicMock()
    local.revisions = {}
    revision = MagicMock(id=2, number=3)
    revision.sqlite.file.filename = "schema.zip"
    revision.rasters = []
    schematisation = MagicMock(id=1, name="Schema")
    directory = tmp_path / "revision"
    directory.mkdir()

    with (
        patch("rana_qgis_plugin.simulation.utils.ThreediCalls") as calls,
        patch(
            "rana_qgis_plugin.simulation.utils.get_download_file",
            side_effect=RuntimeError("download failed"),
        ),
    ):
        calls.return_value.download_schematisation_revision_sqlite.return_value = (
            MagicMock()
        )
        calls.return_value.fetch_schematisation_revision_3di_models.return_value = []

        with pytest.raises(RuntimeError, match="download failed"):
            download_required_files(
                schematisation, revision, str(directory), local, False, MagicMock()
            )

    assert not directory.exists()


def test_handle_csv_header_accepts_supported_columns():
    assert handle_csv_header(["id", "timeseries"]) is None
    assert handle_csv_header(["timeseries", "id"]) is None


def test_handle_csv_header_rejects_unexpected_columns():
    error = handle_csv_header(["id", "type", "connection_node_id", "timeseries"])

    assert error is not None
    assert "connection_node_id" in error
    assert "type" in error
