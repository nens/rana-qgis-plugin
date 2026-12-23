from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from osgeo import gdal
from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer

from rana_qgis_plugin.layer_management.layer_dirty_flags import (
    DATA_FINGERPRINT_PROPERTY,
    DATA_SYNC_STATE_PROPERTY,
    is_data_dirty,
)
from rana_qgis_plugin.layer_management.layer_manager import RanaFileLayerRef
from rana_qgis_plugin.layer_management.layer_sync_state import LayerSyncState
from rana_qgis_plugin.layer_management.raster_dirty_evaluator import (
    evaluate_raster_data_dirty,
)
from rana_qgis_plugin.loader import Loader
from rana_qgis_plugin.network_manager import NetworkUnavailableError
from rana_qgis_plugin.utils import api
from rana_qgis_plugin.utils.data_models import (
    OpenFileRequest,
    OpenVectorFileRequest,
)
from rana_qgis_plugin.utils.qgis import get_qml_path_for_raster


def create_test_raster(path: Path) -> None:
    """Create a tiny valid GeoTIFF for the real layer-opening path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    dataset = gdal.GetDriverByName("GTiff").Create(str(path), 2, 2, 1, gdal.GDT_Byte)
    dataset.GetRasterBand(1).WriteRaster(0, 0, 2, 2, b"\x00" * 4)
    dataset = None


def create_test_vector(path: Path) -> None:
    """Create a minimal GeoPackage with one point layer."""
    from osgeo import ogr, osr

    driver = ogr.GetDriverByName("GPKG")
    dataset = driver.CreateDataSource(str(path))
    spatial_ref = osr.SpatialReference()
    spatial_ref.ImportFromEPSG(4326)
    dataset.CreateLayer("points", spatial_ref, ogr.wkbPoint)
    dataset = None


def create_test_vector_with_table(path: Path) -> None:
    """Create a minimal GeoPackage containing a vector layer and a table."""
    from osgeo import ogr, osr

    driver = ogr.GetDriverByName("GPKG")
    dataset = driver.CreateDataSource(str(path))
    spatial_ref = osr.SpatialReference()
    spatial_ref.ImportFromEPSG(4326)
    dataset.CreateLayer("points", spatial_ref, ogr.wkbPoint)
    dataset.CreateLayer("attributes", None, ogr.wkbNone)
    dataset = None


@pytest.mark.parametrize(
    "entrypoint", ["download_and_open_file", "download_and_open_vector_file"]
)
def test_project_file_open_pins_latest_ref_and_merges_details(entrypoint):
    loader = Loader(None)
    file_item = {"id": "roads.gpkg", "data_type": "vector"}
    details = {"descriptor_id": "descriptor"}
    request = (
        OpenFileRequest(project={"id": "project"}, file_item=file_item)
        if entrypoint == "download_and_open_file"
        else OpenVectorFileRequest(
            project={"id": "project"}, file_item=file_item, children=()
        )
    )

    with (
        patch("rana_qgis_plugin.loader.get_latest_file_ref", return_value="ref-1"),
        patch(
            "rana_qgis_plugin.loader.get_project_file_details",
            return_value=details,
        ),
        patch.object(loader, "download_and_open") as download,
    ):
        getattr(loader, entrypoint)(request)

    passed_request = download.call_args.args[0]
    assert passed_request.file_item == {
        "id": "roads.gpkg",
        "data_type": "vector",
        "descriptor_id": "descriptor",
        "ref": "ref-1",
    }


@pytest.mark.parametrize(
    "failure",
    [
        NetworkUnavailableError(),
        api.RanaFetchError("failed", "url", {}),
        None,
        "no-details",
    ],
)
def test_project_file_open_falls_back_without_changing_file_item(failure):
    loader = Loader(None)
    file_item = {"id": "dem.tif", "data_type": "raster"}
    request = OpenFileRequest(project={"id": "project"}, file_item=file_item)
    details = MagicMock(return_value=None) if failure == "no-details" else MagicMock()
    latest = (
        MagicMock(side_effect=failure)
        if isinstance(failure, BaseException)
        else MagicMock(return_value=failure)
    )

    with (
        patch("rana_qgis_plugin.loader.get_latest_file_ref", latest),
        patch("rana_qgis_plugin.loader.get_project_file_details", details),
        patch.object(loader, "download_and_open") as download,
    ):
        loader.download_and_open_file(request)

    assert download.call_args.args[0].file_item is file_item


def test_project_file_opens_stamp_file_ref_on_file_layer_variants(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    gpkg_path = tmp_path / "roads.gpkg"
    create_test_vector_with_table(gpkg_path)
    project_data = {"id": "project", "name": "Project"}
    file_item = {"id": "roads.gpkg", "data_type": "vector", "ref": "ref-1"}

    loader.open_file(str(gpkg_path), project_data, file_item)
    opened = list(project.mapLayers().values())
    assert opened
    assert {RanaFileLayerRef.from_layer(layer).file_ref for layer in opened} == {
        "ref-1"
    }

    project.clear()
    loader.open_layer(
        str(gpkg_path), project_data, file_item, "points", layer_id="points-id"
    )
    loader.open_table(
        str(gpkg_path), project_data, file_item, "attributes", table_id="table-id"
    )
    refs = [
        RanaFileLayerRef.from_layer(layer) for layer in project.mapLayers().values()
    ]
    assert {ref.file_ref for ref in refs if ref is not None} == {"ref-1"}

    project.clear()
    loader.open_layer(str(gpkg_path), project_data, {"id": "roads.gpkg"}, "points")
    ref = RanaFileLayerRef.from_layer(next(iter(project.mapLayers().values())))
    assert ref is not None
    assert ref.file_ref is None
    project.clear()


def test_open_file_captures_and_replaces_raster_baseline(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    cache_dir = tmp_path / "cache"
    raster_path = cache_dir / "project" / "files" / "dem" / "dem.tif"
    create_test_raster(raster_path)
    project_data = {"id": "project", "name": "Project"}
    file_item = {"id": "dem.tif", "data_type": "raster"}

    with patch(
        "rana_qgis_plugin.layer_management.file_fingerprint.rana_cache_dir",
        return_value=str(cache_dir),
    ):
        # open_file is the callback after the download task has written the file.
        loader.open_file(str(raster_path), project_data, file_item)
        layer = next(iter(project.mapLayers().values()))
        original_baseline = layer.customProperty(DATA_FINGERPRINT_PROPERTY)
        assert original_baseline
        assert evaluate_raster_data_dirty(layer) is LayerSyncState.CLEAN

        # A main-file change makes the old layer dirty. Reopening via the
        # download callback replaces it and captures the downloaded state.
        raster_path.write_bytes(raster_path.read_bytes() + b"changed raster")
        assert evaluate_raster_data_dirty(layer) is LayerSyncState.DIRTY

        old_layer_id = layer.id()
        loader.open_file(str(raster_path), project_data, file_item)
        reopened_layer = next(iter(project.mapLayers().values()))
        assert reopened_layer.id() != old_layer_id
        assert (
            reopened_layer.customProperty(DATA_FINGERPRINT_PROPERTY)
            != original_baseline
        )
        assert evaluate_raster_data_dirty(reopened_layer) is LayerSyncState.CLEAN

    project.clear()


def test_open_file_clears_stale_vector_dirty_flags_from_qml(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    gpkg_path = tmp_path / "cache" / "project" / "files" / "roads" / "roads.gpkg"
    gpkg_path.parent.mkdir(parents=True)
    create_test_vector(gpkg_path)
    styled_layer = QgsVectorLayer(f"{gpkg_path}|layername=points", "points", "ogr")
    styled_layer.setCustomProperty(DATA_SYNC_STATE_PROPERTY, "dirty")
    styled_layer.setCustomProperty("rana/style_dirty", True)
    styled_layer.saveNamedStyle(str(gpkg_path.parent / "points.qml"))
    project_data = {"id": "project", "name": "Project"}
    file_item = {"id": "roads.gpkg", "data_type": "vector"}

    loader.open_file(str(gpkg_path), project_data, file_item)

    layer = next(iter(project.mapLayers().values()))
    assert RanaFileLayerRef.from_layer(layer) is not None
    assert not is_data_dirty(layer)
    assert layer.customProperty("rana/style_dirty") is None
    project.clear()


def test_open_file_clears_stale_raster_dirty_flags_from_qml(
    tmp_path: Path, qgis_application
):
    """A raster's sidecar QML must not re-apply stale Rana dirty flags.

    QGIS loads `<stem>.qml` as the layer's default style while constructing
    `QgsRasterLayer`, before any plugin code runs, so a style uploaded while
    it was dirty would otherwise mark every later open dirty again.
    """
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    cache_dir = tmp_path / "cache"
    raster_path = cache_dir / "project" / "files" / "dem" / "dem.tif"
    create_test_raster(raster_path)
    styled_layer = QgsRasterLayer(str(raster_path), "dem.tif")
    styled_layer.setCustomProperty(DATA_SYNC_STATE_PROPERTY, "dirty")
    styled_layer.setCustomProperty("rana/style_dirty", True)
    styled_layer.saveNamedStyle(str(get_qml_path_for_raster(raster_path)))
    del styled_layer
    project_data = {"id": "project", "name": "Project"}
    file_item = {"id": "dem.tif", "data_type": "raster"}

    with patch(
        "rana_qgis_plugin.layer_management.file_fingerprint.rana_cache_dir",
        return_value=str(cache_dir),
    ):
        loader.open_file(str(raster_path), project_data, file_item)

    layer = next(iter(project.mapLayers().values()))
    assert RanaFileLayerRef.from_layer(layer) is not None
    assert not is_data_dirty(layer)
    assert layer.customProperty("rana/style_dirty") is None
    project.clear()


def test_raster_qml_sidecar_name_matches_between_download_and_open(tmp_path: Path):
    """The download writes the sidecar; the open path strips Rana flags out
    of it. If those names ever disagree the strip silently never runs, while
    QGIS still auto-loads the unstripped file during layer construction.
    """
    raster_path = tmp_path / "dem.tif"

    written_by_download = get_qml_path_for_raster(raster_path)
    read_by_open_path = get_qml_path_for_raster(raster_path)

    assert written_by_download == read_by_open_path == tmp_path / "dem.qml"
    # The name QGIS itself auto-loads is the file stem, not the full filename.
    assert written_by_download.name != f"{raster_path.name}.qml"


@pytest.mark.parametrize(
    "stamps, ref, local_exists, expected",
    [
        ([], "ref-1", True, False),
        (["ref-1", "ref-1"], "ref-1", True, True),
        (["ref-1", "ref-0"], "ref-1", True, False),
        (["ref-1", None], "ref-1", True, False),
        (["ref-1"], "ref-1", False, False),
        (["ref-1"], None, True, False),
    ],
    ids=["no-layers", "same", "different", "unstamped", "no-local-file", "no-ref"],
)
def test_download_and_open_skips_download_only_for_same_version(
    tmp_path: Path, qgis_application, stamps, ref, local_exists, expected
):
    project = QgsProject.instance()
    project.clear()
    for file_ref in stamps:
        layer = QgsVectorLayer("Point?crs=EPSG:4326", "points", "memory")
        RanaFileLayerRef(
            project_id="project", file_id="roads.gpkg", file_ref=file_ref
        ).apply_to(layer)
        project.addMapLayer(layer, False)
    other = QgsVectorLayer("Point?crs=EPSG:4326", "other", "memory")
    RanaFileLayerRef(
        project_id="project", file_id="other.gpkg", file_ref="ref-x"
    ).apply_to(other)
    project.addMapLayer(other, False)

    local = tmp_path / "roads.gpkg"
    if local_exists:
        local.touch()
    context = MagicMock(local_file_path=local)
    file_item = {"id": "roads.gpkg", "data_type": "vector"}
    if ref:
        file_item["ref"] = ref
    request = OpenFileRequest(project={"id": "project"}, file_item=file_item)
    loader = Loader(MagicMock())
    callback = MagicMock()

    with (
        patch("rana_qgis_plugin.loader.RanaFileDownloader") as downloader,
        patch("rana_qgis_plugin.loader.DownloadTask") as task,
        patch("rana_qgis_plugin.loader.QgsApplication"),
    ):
        loader.download_and_open(request, callback, context)
        loader.download_and_open(
            request, callback, context, lock_key=("project", "publication")
        )

    if expected:
        callback.assert_called_once_with(str(local), {"id": "project"}, file_item)
        assert task.call_count == 1  # only the publication-keyed call downloads
    else:
        callback.assert_not_called()
        assert task.call_count == 2
    project.clear()


def open_vector(tmp_path: Path, file_ref: str | None):
    """Open points via open_layer into a clean project; return (loader, layer)."""
    gpkg_path = tmp_path / "roads.gpkg"
    if not gpkg_path.exists():
        create_test_vector(gpkg_path)
    loader = Loader(None)
    file_item = {"id": "roads.gpkg", "data_type": "vector", "ref": file_ref}
    loader.open_layer(
        str(gpkg_path), {"id": "p", "name": "P"}, file_item, "points", layer_id="l1"
    )
    project = QgsProject.instance()
    layers = list(project.mapLayers().values())
    assert len(layers) == 1
    return loader, layers[0]


def reopen(tmp_path: Path, loader: Loader, file_ref: str | None) -> list:
    removed = []
    project = QgsProject.instance()
    project.layersWillBeRemoved.connect(removed.extend)
    file_item = {"id": "roads.gpkg", "data_type": "vector", "ref": file_ref}
    loader.open_layer(
        str(tmp_path / "roads.gpkg"),
        {"id": "p", "name": "P"},
        file_item,
        "points",
        layer_id="l1",
    )
    project.layersWillBeRemoved.disconnect(removed.extend)
    return removed


def test_same_version_reopen_keeps_layer_and_edits(tmp_path: Path, qgis_application):
    project = QgsProject.instance()
    project.clear()
    loader, layer = open_vector(tmp_path, "ref-1")
    layer.startEditing()
    layer_id = layer.id()

    removed = reopen(tmp_path, loader, "ref-1")

    assert removed == []
    assert list(project.mapLayers()) == [layer_id]
    assert project.mapLayer(layer_id) is layer
    assert layer.isEditable()
    assert len(project.layerTreeRoot().findLayers()) == 1
    layer.rollBack()
    project.clear()


@pytest.mark.parametrize("first_by_layer", [True, False])
def test_same_version_reopen_across_open_layer_and_open_file_keeps_layer(
    tmp_path: Path, qgis_application, first_by_layer
):
    project = QgsProject.instance()
    project.clear()
    gpkg_path = tmp_path / "roads.gpkg"
    create_test_vector(gpkg_path)
    loader = Loader(None)
    proj = {"id": "p", "name": "P"}
    file_item = {"id": "roads.gpkg", "data_type": "vector", "ref": "ref-1"}

    def open_by_layer():
        loader.open_layer(
            str(gpkg_path), proj, file_item, "points", layer_id="points-id"
        )

    def open_by_file():
        loader.open_file(str(gpkg_path), proj, file_item)

    first, second = (
        (open_by_layer, open_by_file)
        if first_by_layer
        else (open_by_file, open_by_layer)
    )
    first()
    layers = list(project.mapLayers().values())
    assert len(layers) == 1
    layer = layers[0]
    layer.setCustomProperty(DATA_SYNC_STATE_PROPERTY, LayerSyncState.DIRTY.value)
    removed = []
    project.layersWillBeRemoved.connect(removed.extend)

    second()

    project.layersWillBeRemoved.disconnect(removed.extend)
    assert removed == []
    assert list(project.mapLayers().values()) == [layer]
    assert layer.customProperty(DATA_SYNC_STATE_PROPERTY) == LayerSyncState.DIRTY.value
    project.clear()


@pytest.mark.parametrize("existing_ref, new_ref", [("ref-1", "ref-2"), (None, "ref-1")])
def test_other_version_or_unstamped_reopen_replaces_layer(
    tmp_path: Path, qgis_application, existing_ref, new_ref
):
    project = QgsProject.instance()
    project.clear()
    loader, layer = open_vector(tmp_path, existing_ref)
    old_id = layer.id()

    removed = reopen(tmp_path, loader, new_ref)

    assert removed == [old_id]
    assert len(project.mapLayers()) == 1
    assert old_id not in project.mapLayers()
    project.clear()


def test_reopen_with_duplicate_same_version_layers_keeps_first(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader, first = open_vector(tmp_path, "ref-1")
    group = project.layerTreeRoot().findLayer(first.id()).parent()
    duplicate = first.clone()
    project.addMapLayer(duplicate, False)
    group.addLayer(duplicate)

    removed = reopen(tmp_path, loader, "ref-1")

    assert removed == []
    assert set(project.mapLayers()) == {first.id(), duplicate.id()}
    project.clear()


def test_same_version_raster_reopen_keeps_baseline_and_dirty_state(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    cache_dir = tmp_path / "cache"
    raster_path = cache_dir / "project" / "files" / "dem" / "dem.tif"
    create_test_raster(raster_path)
    project_data = {"id": "project", "name": "Project"}
    file_item = {"id": "dem.tif", "data_type": "raster", "ref": "ref-1"}

    with patch(
        "rana_qgis_plugin.layer_management.file_fingerprint.rana_cache_dir",
        return_value=str(cache_dir),
    ):
        loader.open_file(str(raster_path), project_data, file_item)
        layer = next(iter(project.mapLayers().values()))
        assert layer.customProperty(DATA_FINGERPRINT_PROPERTY)
        layer.setCustomProperty(DATA_FINGERPRINT_PROPERTY, "old-baseline")
        assert evaluate_raster_data_dirty(layer) is LayerSyncState.DIRTY

        loader.open_file(str(raster_path), project_data, file_item)

        assert list(project.mapLayers().values()) == [layer]
        assert layer.customProperty(DATA_FINGERPRINT_PROPERTY) == "old-baseline"
        assert evaluate_raster_data_dirty(layer) is LayerSyncState.DIRTY
    project.clear()
