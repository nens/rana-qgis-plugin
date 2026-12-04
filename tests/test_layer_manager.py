from pathlib import Path
from unittest.mock import Mock, PropertyMock, patch

import pytest
from qgis.core import Qgis, QgsLayerTreeGroup, QgsProject, QgsVectorLayer

import rana_qgis_plugin.layer_management.layer_manager as lm
from rana_qgis_plugin.layer_management.layer_dirty_flags import (
    is_data_dirty,
    is_style_dirty,
)
from rana_qgis_plugin.utils.qgis import get_qml_name_for_layer

# --- Test rana refs ---


def test_rana_refs_round_trip():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")

    lm.set_rana_refs(
        layer,
        lm.RanaLayerRef("project", "folder/file.gpkg", "descriptor", "layer"),
    )

    assert lm.get_rana_refs(layer) == lm.RanaLayerRef(
        project_id="project",
        file_id="folder/file.gpkg",
        descriptor_id="descriptor",
        layer_id="layer",
    )
    assert lm.is_rana_linked(layer)


def test_publication_ref_round_trip():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    ref = lm.PublicationLayerRef(
        project_id="project",
        publication_id="publication",
        node_path="Map/Folder/Roads",
        file_id="file",
        descriptor_id="descriptor",
        layer_in_file="roads",
    )

    lm.set_publication_ref(layer, ref)

    assert lm.get_publication_ref(layer) == ref


@pytest.mark.parametrize(
    "property_key",
    [
        "rana/project_id",
        "rana/publication_id",
        "rana/publication_node_path",
        "rana/file_id",
        "rana/descriptor_id",
        "rana/layer_in_file",
    ],
)
def test_publication_ref_missing_property_returns_none(property_key):
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_publication_ref(
        layer,
        lm.PublicationLayerRef("p", "pub", "Map/Roads", "f", "d", "roads"),
    )
    layer.removeCustomProperty(property_key)

    assert lm.get_publication_ref(layer) is None


def test_unlinked_layer_has_no_rana_refs():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")

    assert lm.get_rana_refs(layer) is None
    assert not lm.is_rana_linked(layer)


def test_project_name_round_trips_through_layer_property():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    ref = lm.RanaLayerRef("project", "file.gpkg", project_name="Project Alpha")

    lm.set_rana_refs(layer, ref)

    assert layer.customProperty("rana/project_name") == "Project Alpha"
    assert lm.get_rana_refs(layer) == ref


def test_layer_without_project_name_still_has_a_valid_ref():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    layer.setCustomProperty("rana/project_id", "project")
    layer.setCustomProperty("rana/file_id", "file.gpkg")

    ref = lm.get_rana_refs(layer)

    assert ref == lm.RanaLayerRef("project", "file.gpkg")
    assert ref.project_name is None


def test_clear_rana_refs_removes_project_name():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(layer, lm.RanaLayerRef("project", "f", project_name="A"))

    lm.clear_rana_refs(layer)

    assert layer.customProperty("rana/project_name") is None


def test_clear_rana_refs():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(layer, lm.RanaLayerRef("project", "file.gpkg"))

    lm.clear_rana_refs(layer)

    assert lm.get_rana_refs(layer) is None


def test_find_schematisation_group_matches_normalized_path(tmp_path):
    root = QgsProject.instance().layerTreeRoot()
    group = root.addGroup("Schematisation")
    db_filepath = tmp_path / "schema.gpkg"
    group.setCustomProperty("rana/schematisation_db_filepath", str(db_filepath))

    assert (
        lm.find_schematisation_group(str(tmp_path / "folder" / ".." / "schema.gpkg"))
        == group
    )


def test_find_schematisation_group_returns_none_when_not_found(tmp_path):
    assert lm.find_schematisation_group(str(tmp_path / "missing.gpkg")) is None


# --- Test layer management ---


def _create_test_gpkg(
    tmp_path: Path, name: str, *layer_names: str, tables: tuple[str, ...] = ()
) -> Path:
    """Create a minimal GeoPackage with named point layers."""
    from osgeo import ogr, osr

    gpkg_path = tmp_path / name
    drv = ogr.GetDriverByName("GPKG")
    ds = drv.CreateDataSource(str(gpkg_path))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    for layer_name in layer_names:
        geom_type = ogr.wkbLineString if "line" in layer_name else ogr.wkbPoint
        ds.CreateLayer(layer_name, srs, geom_type)
    for table_name in tables:
        ds.CreateLayer(table_name, geom_type=ogr.wkbNone)
    ds = None
    return gpkg_path


def _create_test_raster(tmp_path: Path, name: str) -> Path:
    """Create a minimal GeoTIFF raster."""
    from osgeo import gdal, osr

    path = tmp_path / name
    driver = gdal.GetDriverByName("GTiff")
    ds = driver.Create(str(path), 4, 4, 1, gdal.GDT_Byte)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    ds.SetGeoTransform([0, 1, 0, 0, 0, -1])
    ds.GetRasterBand(1).WriteRaster(0, 0, 4, 4, b"\x00" * 16)
    ds = None
    return path


@pytest.fixture(autouse=True)
def clean_project(qgis_application):
    """Start each test with an empty QGIS project."""
    QgsProject.instance().clear()
    yield
    QgsProject.instance().clear()


REF = lm.RanaLayerRef(
    project_id="proj-1",
    file_id="folder/sub/data.gpkg",
    descriptor_id="desc-1",
)
PARENTS = ["Project A", "files", "folder", "sub", "data.gpkg"]


class TestFindOrCreateRanaGroups:
    def test_creates_nested_groups(self):
        group = lm.find_or_create_rana_groups(PARENTS, "proj-1")
        assert group.name() == "data.gpkg"
        root = QgsProject.instance().layerTreeRoot()
        top = root.findGroup("Project A")
        assert top is not None
        assert top.customProperty("rana/project_id") == "proj-1"
        assert top.customProperty("rana/path_segment") == "Project A"

    def test_reuses_existing_groups(self):
        group1 = lm.find_or_create_rana_groups(PARENTS, "proj-1")
        group2 = lm.find_or_create_rana_groups(PARENTS, "proj-1")
        assert group1 is group2

    def test_different_project_creates_separate_groups(self):
        group1 = lm.find_or_create_rana_groups(["Project A"], "proj-1")
        group2 = lm.find_or_create_rana_groups(["Project A"], "proj-2")
        assert group1 is not group2
        root = QgsProject.instance().layerTreeRoot()
        assert len([c for c in root.children() if c.name() == "Project A"]) == 2


def test_open_vector_layer(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "test.gpkg", "points")
    layer = lm.open_rana_vector_layer(str(gpkg), "points", PARENTS, REF)
    assert layer is not None
    assert layer.isValid()
    assert layer.name() == "points"
    refs = lm.get_rana_refs(layer)
    assert refs == REF
    group = lm.find_or_create_rana_groups(PARENTS, "proj-1")
    child_names = [
        c.layer().name() for c in group.children() if hasattr(c, "layer") and c.layer()
    ]
    assert ["points"] == child_names
    # check repeat open does not create a new layer
    lm.open_rana_vector_layer(str(gpkg), "points", PARENTS, REF)
    group = lm.find_or_create_rana_groups(PARENTS, "proj-1")
    child_names = [
        c.layer().name() for c in group.children() if hasattr(c, "layer") and c.layer()
    ]
    assert ["points"] == child_names


def test_open_vector_layer_invalid(tmp_path):
    layer = lm.open_rana_vector_layer(
        str(tmp_path / "nonexistent.gpkg"), "nope", PARENTS, REF
    )
    assert layer is None


def test_open_rana_vector_table_invalid(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "test.gpkg", "points")

    table = lm.open_rana_vector_layer(str(gpkg), "missing_table", PARENTS, REF)

    assert table is None


def test_open_rana_vector_layers(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "test.gpkg", "points", "lines")
    layers = lm.open_rana_vector_layers(str(gpkg), ["points", "lines"], PARENTS, REF)
    assert len(layers) == 2
    assert {l.name() for l in layers} == {"points", "lines"}


def test_open_raster(tmp_path):
    tif = _create_test_raster(tmp_path, "dem.tif")
    layer = lm.open_rana_raster(str(tif), PARENTS, REF)
    assert layer is not None
    assert layer.isValid()
    assert layer.name() == "dem.tif"
    assert lm.get_rana_refs(layer) == REF


def test_open_vector_layer_ignores_dirty_flags_stored_in_the_qml(tmp_path):
    """A style synced while dirty carries rana/style_dirty inside its QML.

    Reopening such a file must not restore that flag, or the layer looks
    dirty before the user has touched it (KI-004).
    """
    gpkg = _create_test_gpkg(tmp_path, "styled.gpkg", "points")
    layer_name = "points"
    styled = QgsVectorLayer(f"{gpkg}|layername={layer_name}", layer_name, "ogr")
    styled.setCustomProperty("rana/style_dirty", True)
    styled.setCustomProperty("rana/data_sync_state", "dirty")
    styled.setCustomProperty("rana/file_id", "stale/other.gpkg")
    qml_path = gpkg.parent / get_qml_name_for_layer(layer_name)
    styled.saveNamedStyle(str(qml_path))

    layer = lm.open_rana_vector_layer(str(gpkg), layer_name, PARENTS, REF)

    assert layer is not None
    assert not is_style_dirty(layer)
    assert not is_data_dirty(layer)
    # The stale reference in the QML must not override the real one.
    assert lm.get_rana_refs(layer) == REF


def test_open_raster_invalid(tmp_path):
    layer = lm.open_rana_raster(str(tmp_path / "nonexistent.tif"), PARENTS, REF)
    assert layer is None


def test_open_rana_wms():
    descriptor = {
        "links": [{"rel": "wms", "href": "https://example.test/wms"}],
    }
    layers = [{"code": "depth", "name": "Depth", "label": "Maximum depth"}]

    with patch.object(lm, "QgsRasterLayer") as raster_layer:
        with patch.object(lm, "add_layer_to_group") as add_layer:
            raster_layer.return_value.isValid.return_value = True
            opened = lm.open_rana_wms(descriptor, layers, PARENTS + ["wms"], "proj-1")

    raster_layer.assert_called_once()
    uri, name, provider = raster_layer.call_args.args
    assert "layers=depth" in uri
    assert "url=https%3A%2F%2Fexample.test%2Fwms" in uri
    assert name == "Depth (Maximum depth)"
    assert provider == "wms"
    assert opened == [raster_layer.return_value]
    group = lm.find_or_create_rana_groups(PARENTS + ["wms"], "proj-1")
    add_layer.assert_called_once_with(raster_layer.return_value, group)


@pytest.mark.parametrize(
    "descriptor, layers",
    [
        ({}, [{"code": "depth", "name": "Depth", "label": "Depth"}]),
        ({"links": [{"rel": "other", "href": "https://example.test"}]}, []),
        ({"links": [{"rel": "wms", "href": "https://example.test/wms"}]}, []),
    ],
)
def test_open_rana_wms_without_openable_layers(descriptor, layers):
    assert lm.open_rana_wms(descriptor, layers, PARENTS, "proj-1") == []


@pytest.mark.parametrize(
    "wip_replace_requested, expected_filename",
    [(True, "wip.gpkg"), (False, "schema.gpkg")],
)
def test_open_rana_schematisation_tags_loaded_group(
    wip_replace_requested: bool, expected_filename: str
):
    revision = Mock()
    type(revision).schematisation_db_filepath = PropertyMock(
        return_value="/tmp/schema.gpkg"
    )
    type(revision).schematisation_dir = PropertyMock(return_value="/tmp")
    wip_revision = Mock()
    type(wip_revision).schematisation_db_filepath = PropertyMock(
        return_value="/tmp/wip.gpkg"
    )
    type(wip_revision).schematisation_dir = PropertyMock(return_value="/tmp")

    local_schematisation = type(
        "LocalSchematisation",
        (),
        {
            "id": 42,
            "revisions": {7: revision},
            "wip_revision": wip_revision,
        },
    )()
    with patch.object(lm, "load_local_schematisation") as load:
        load.return_value = "Rana schematisation: schema"
        lm.open_rana_schematisation(
            Mock(),
            "Project",
            "project-id",
            local_schematisation,
            7,
            wip_replace_requested=wip_replace_requested,
            parents=["Project", "files", "folder"],
            group_name="schema",
        )

    group = lm.find_or_create_rana_groups(["Project", "files", "folder"], "project-id")
    group = group.findGroup("Rana schematisation: schema")
    assert group is not None
    assert group.customProperty("rana/schematisation_id") == 42
    assert group.customProperty("rana/revision_number") == 7
    assert (
        group.customProperty("rana/schematisation_db_filepath")
        == "/tmp/" + expected_filename
    )
    assert load.call_args.kwargs["parents"] == [
        "Project",
        "files",
        "folder",
    ]
    assert load.call_args.kwargs["group_name"] == "schema"
