from pathlib import Path

import pytest

from rana_qgis_plugin.layer_management.layer_manager import RanaFileLayerRef
from rana_qgis_plugin.utils.data_models import (
    DataType,
    StyleUploadItem,
    UploadableLayerItem,
)
from tests.loader.helpers import make_loader


@pytest.fixture
def no_network(monkeypatch):
    """Fail the test if a data upload reaches its first network call."""

    def fake_lookup(project_id, query, raise_on_error=False):
        raise AssertionError("network reached")

    monkeypatch.setattr("rana_qgis_plugin.loader.get_tenant_project_file", fake_lookup)


@pytest.fixture
def no_style_network(monkeypatch):
    """Fail the test if a style upload reaches its first network call."""

    def fake_descriptor(descriptor_id):
        raise AssertionError("network reached")

    monkeypatch.setattr(
        "rana_qgis_plugin.loader.get_tenant_file_descriptor", fake_descriptor
    )


@pytest.fixture
def remote_lookup(monkeypatch):
    """Stub the first network call of a data upload and record its arguments."""
    calls = []

    def fake_lookup(project_id, query, raise_on_error=False):
        calls.append((project_id, query))
        return {"path": query["path"]}

    monkeypatch.setattr("rana_qgis_plugin.loader.get_tenant_project_file", fake_lookup)
    return calls


@pytest.mark.parametrize(
    ("file_id", "local_name", "refused"),
    [
        ("bar.gpkg", "bar.gpkg", False),
        ("bar.gpkg", "foreign.gpkg", True),
        ("folder/sub/bar.gpkg", "bar.gpkg", False),
        ("folder/bar.gpkg", "bar.shp", True),
        ("folder/we:ird?.gpkg", "we_ird_.gpkg", False),
        ("folder/bar.gpkg.", "bar.gpkg", False),
    ],
)
def test_guard_compares_local_name_with_sanitized_remote_name(
    tmp_path: Path, file_id: str, local_name: str, refused: bool
):
    loader, communication = make_loader()

    result = loader.refuse_mismatched_local_file(
        "layer", tmp_path / local_name, file_id
    )

    assert result is refused
    assert communication.bar_warn.called is refused


def test_data_upload_refuses_local_file_with_other_name_before_network(
    tmp_path: Path, no_network
):
    loader, communication = make_loader()
    item = UploadableLayerItem(
        RanaFileLayerRef("project", "folder/bar.gpkg", descriptor_id="desc"),
        tmp_path / "foreign.gpkg",
        "bar",
        "Project",
    )

    assert loader.verify_data_target(item, []) is False
    assert "does not match" in communication.bar_warn.call_args.args[0]


def test_data_upload_reaches_remote_check_when_names_match(
    tmp_path: Path, remote_lookup
):
    loader, communication = make_loader()
    item = UploadableLayerItem(
        RanaFileLayerRef("project", "folder/bar.gpkg", descriptor_id="desc"),
        tmp_path / "bar.gpkg",
        "bar",
        "Project",
    )

    assert loader.verify_data_target(item, []) is True
    assert remote_lookup == [("project", {"path": "folder/bar.gpkg"})]
    communication.bar_warn.assert_not_called()


def test_style_upload_refuses_local_file_with_other_name(
    tmp_path: Path, no_style_network
):
    loader, communication = make_loader()
    item = StyleUploadItem(
        data_type=DataType.vector,
        local_file_path=str(tmp_path / "foreign.gpkg"),
        file_ref_str="file bar.gpkg",
        upload_func=lambda files: None,
        project_id="project",
        descriptor_id="desc",
        file_id="folder/bar.gpkg",
    )

    assert loader.verify_style_target(item, []) is False
    assert "does not match" in communication.bar_warn.call_args.args[0]
