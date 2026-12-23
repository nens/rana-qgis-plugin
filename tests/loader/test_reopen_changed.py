from unittest.mock import patch

import pytest
from osgeo import gdal
from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtWidgets import QMessageBox

from rana_qgis_plugin.layer_management.layer_dirty_flags import (
    DATA_FINGERPRINT_PROPERTY,
    DATA_SYNC_STATE_PROPERTY,
)
from rana_qgis_plugin.layer_management.layer_manager import RanaFileLayerRef
from rana_qgis_plugin.network_manager import NetworkUnavailableError
from rana_qgis_plugin.utils.data_models import (
    OpenFileRequest,
    OpenVectorFileRequest,
    VectorLayerRef,
    VectorTableRef,
)

from .helpers import make_loader

PROJECT = {"id": "project", "name": "Project", "slug": "project"}


@pytest.fixture
def qgis_project(qgis_application):
    project = QgsProject.instance()
    project.clear()
    yield project
    project.clear()


def add_layer(project, file_id, name, file_ref, dirty=False, table=False):
    uri = "none?field=id:integer" if table else "point?crs=epsg:4326"
    layer = QgsVectorLayer(uri, name, "memory")
    RanaFileLayerRef(
        project_id="project", file_id=file_id, layer_id=name, file_ref=file_ref
    ).apply_to(layer)
    if dirty:
        layer.setCustomProperty(DATA_SYNC_STATE_PROPERTY, "dirty")
    project.addMapLayer(layer)
    return layer


def file_request(file_id):
    return OpenFileRequest(PROJECT, {"id": file_id, "data_type": "vector"})


def vector_request(file_id, *children):
    return OpenVectorFileRequest(PROJECT, {"id": file_id}, tuple(children))


def open_batch(requests, latest="v2", answer=QMessageBox.StandardButton.Yes):
    """Run open_items with a fake latest ref, fake downloads and a fake box."""
    loader, communication = make_loader()
    with (
        patch(
            "rana_qgis_plugin.loader.get_latest_file_ref",
            side_effect=lambda project_id, file_id: (
                latest if not isinstance(latest, Exception) else _raise(latest)
            ),
        ),
        patch(
            "rana_qgis_plugin.loader.get_project_file_details",
            return_value={"last_modified": 1},
        ),
        patch.object(QMessageBox, "exec", return_value=answer) as box,
        patch.object(loader, "download_and_open_file") as open_file,
        patch.object(loader, "download_and_open_vector_file") as open_vector,
    ):
        loader.open_items(requests)
    return communication, box, open_file, open_vector


def _raise(error):
    raise error


def dispatched(open_file, open_vector):
    return [c.args[0] for c in open_file.call_args_list + open_vector.call_args_list]


def test_changed_dirty_file_is_blocked_and_warned_once(qgis_project):
    add_layer(qgis_project, "a.gpkg", "roads", "v1", dirty=True)
    add_layer(qgis_project, "a.gpkg", "pipes", "v1")

    communication, box, open_file, open_vector = open_batch([file_request("a.gpkg")])

    assert dispatched(open_file, open_vector) == []
    box.assert_not_called()
    communication.bar_warn.assert_called_once()
    message = communication.bar_warn.call_args.args[0]
    assert "a.gpkg" in message and "roads" in message and "pipes" not in message


def test_changed_clean_files_ask_once_and_yes_expands_vector_request(qgis_project):
    add_layer(qgis_project, "a.gpkg", "roads", "v1")
    add_layer(qgis_project, "a.gpkg", "lookup", "v1", table=True)
    add_layer(qgis_project, "b.gpkg", "other", None)

    communication, box, open_file, open_vector = open_batch(
        [vector_request("a.gpkg", VectorLayerRef("new", "new")), file_request("b.gpkg")]
    )

    box.assert_called_once()
    communication.bar_warn.assert_not_called()
    vector, whole = dispatched(open_file, open_vector)[::-1]
    assert vector.children[0] == VectorLayerRef("new", "new")
    assert set(vector.children[1:]) == {
        VectorLayerRef("roads", "roads"),
        VectorTableRef("lookup", "lookup"),
    }
    assert vector.file_item["ref"] == "v2"
    assert whole.file_item["id"] == "b.gpkg"


def test_no_aborts_the_whole_request(qgis_project):
    add_layer(qgis_project, "a.gpkg", "roads", "v1")

    _, _, open_file, open_vector = open_batch(
        [file_request("a.gpkg"), file_request("c.gpkg")],
        answer=QMessageBox.StandardButton.No,
    )

    assert dispatched(open_file, open_vector) == []


def test_same_version_clean_is_not_asked_or_blocked(qgis_project):
    add_layer(qgis_project, "a.gpkg", "roads", "v2")

    communication, box, open_file, open_vector = open_batch([file_request("a.gpkg")])

    box.assert_not_called()
    communication.bar_warn.assert_not_called()
    assert len(dispatched(open_file, open_vector)) == 1


def test_file_without_open_layers_is_untouched(qgis_project):
    request = file_request("a.gpkg")

    _, box, open_file, open_vector = open_batch([request])

    box.assert_not_called()
    assert dispatched(open_file, open_vector) == [request]


def test_lookup_failure_leaves_request_alone(qgis_project):
    add_layer(qgis_project, "a.gpkg", "roads", "v1", dirty=True)
    request = file_request("a.gpkg")

    communication, box, open_file, open_vector = open_batch(
        [request], latest=NetworkUnavailableError()
    )

    box.assert_not_called()
    communication.bar_warn.assert_not_called()
    assert dispatched(open_file, open_vector) == [request]


def test_mixed_batch_blocks_confirms_and_leaves_unchanged(qgis_project):
    add_layer(qgis_project, "blocked.gpkg", "x", "v1", dirty=True)
    add_layer(qgis_project, "changed.gpkg", "y", "v1")
    add_layer(qgis_project, "same.gpkg", "z", "v2")

    communication, box, open_file, open_vector = open_batch(
        [file_request(f) for f in ("blocked.gpkg", "changed.gpkg", "same.gpkg")]
    )

    box.assert_called_once()
    communication.bar_warn.assert_called_once()
    ids = [r.file_item["id"] for r in dispatched(open_file, open_vector)]
    assert ids == ["changed.gpkg", "same.gpkg"]


@pytest.mark.parametrize(
    "request_factory",
    [
        lambda: file_request("a.gpkg"),
        lambda: vector_request("a.gpkg", VectorLayerRef("roads", "roads")),
    ],
    ids=["whole_file", "vector_layer"],
)
def test_same_version_dirty_requested_layer_is_blocked(qgis_project, request_factory):
    add_layer(qgis_project, "a.gpkg", "roads", "v2", dirty=True)

    communication, box, open_file, open_vector = open_batch([request_factory()])

    assert dispatched(open_file, open_vector) == []
    box.assert_not_called()
    communication.bar_warn.assert_called_once()
    message = communication.bar_warn.call_args.args[0]
    assert "a.gpkg" in message and "roads" in message


def test_same_version_dirty_other_layer_does_not_block_vector_request(qgis_project):
    add_layer(qgis_project, "a.gpkg", "foo", "v2", dirty=True)
    add_layer(qgis_project, "a.gpkg", "bar", "v2")
    request = vector_request("a.gpkg", VectorLayerRef("bar", "bar"))

    communication, box, open_file, open_vector = open_batch([request])

    box.assert_not_called()
    communication.bar_warn.assert_not_called()
    (dispatched_request,) = dispatched(open_file, open_vector)
    assert dispatched_request.children == request.children


def test_same_version_dirty_raster_whole_file_is_blocked(qgis_project, tmp_path):
    raster_path = tmp_path / "dem.tif"
    dataset = gdal.GetDriverByName("GTiff").Create(
        str(raster_path), 2, 2, 1, gdal.GDT_Byte
    )
    dataset = None
    layer = QgsRasterLayer(str(raster_path), "dem")
    RanaFileLayerRef(
        project_id="project", file_id="r.tif", layer_id="dem", file_ref="v2"
    ).apply_to(layer)
    layer.setCustomProperty(DATA_FINGERPRINT_PROPERTY, "stale-baseline")
    qgis_project.addMapLayer(layer)

    with patch(
        "rana_qgis_plugin.layer_management.file_fingerprint.rana_cache_dir",
        return_value=str(tmp_path),
    ):
        communication, box, open_file, open_vector = open_batch([file_request("r.tif")])

    assert dispatched(open_file, open_vector) == []
    box.assert_not_called()
    communication.bar_warn.assert_called_once()
    assert "dem" in communication.bar_warn.call_args.args[0]
