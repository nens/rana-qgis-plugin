import io
import json
import zipfile
from pathlib import Path

from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer

from rana_qgis_plugin.layer_management.layer_manager import (
    RanaFileLayerRef,
    open_rana_file_vector_layer,
)
from rana_qgis_plugin.loader import Loader
from rana_qgis_plugin.utils.data_models import DataType
from rana_qgis_plugin.workers.style_layers import (
    capture_layer_styles,
)
from rana_qgis_plugin.workers.styling import (
    PreparedStyleItem,
    RasterStyleBuilder,
    StyleUploadTask,
    VectorStyleBuilder,
    make_file_style_upload_item,
    prepare_style_item,
    write_style_files,
)


def create_geopackage(path: Path, layer_names: list[str]) -> None:
    from osgeo import ogr, osr

    driver = ogr.GetDriverByName("GPKG")
    data_source = driver.CreateDataSource(str(path))
    spatial_reference = osr.SpatialReference()
    spatial_reference.ImportFromEPSG(4326)
    for layer_name in layer_names:
        data_source.CreateLayer(layer_name, spatial_reference, ogr.wkbPoint)
    data_source = None


def create_raster(path: Path) -> None:
    from osgeo import gdal, osr

    raster = gdal.GetDriverByName("GTiff").Create(str(path), 4, 4, 1, gdal.GDT_Byte)
    raster.SetGeoTransform((0, 1, 0, 0, 0, -1))
    spatial_reference = osr.SpatialReference()
    spatial_reference.ImportFromEPSG(4326)
    raster.SetProjection(spatial_reference.ExportToWkt())
    raster.GetRasterBand(1).Fill(1)
    raster = None


def project_layers_for(source: Path) -> list:
    return [
        layer
        for layer in QgsProject.instance().mapLayers().values()
        if str(source) in layer.source()
    ]


def open_two_vector_layers(source: Path) -> list:
    create_geopackage(source, ["roads", "water"])
    ref = RanaFileLayerRef("project", "layers.gpkg", "descriptor")
    open_rana_file_vector_layer(str(source), "roads", ["Project", "layers.gpkg"], ref)
    open_rana_file_vector_layer(str(source), "water", ["Project", "layers.gpkg"], ref)
    return project_layers_for(source)


def test_vector_builder_writes_qml_zip(tmp_path, qgis_application):
    source = tmp_path / "layers.gpkg"
    layers = open_two_vector_layers(source)

    builder = VectorStyleBuilder(
        str(source), "layers.gpkg", capture_layer_styles(layers)
    )
    files = write_style_files(builder.prepare(), tmp_path)

    qml_zip = next(Path(path) for _, name, path, _ in files if name == "qml.zip")
    assert qml_zip.exists()
    with zipfile.ZipFile(qml_zip) as archive:
        assert {"roads.qml", "water.qml"}.issubset(archive.namelist())


def test_vector_builder_names_follow_rana_layer_name_not_display_name(
    tmp_path, qgis_application
):
    source = tmp_path / "layers.gpkg"
    create_geopackage(source, ["my layer/1", "water"])
    ref = RanaFileLayerRef("project", "layers.gpkg", "descriptor")
    parents = ["Project", "layers.gpkg"]
    open_rana_file_vector_layer(str(source), "my layer/1", parents, ref)
    open_rana_file_vector_layer(str(source), "water", parents, ref)
    layers = project_layers_for(source)
    for layer in layers:
        layer.setName(f"Renamed {layer.name()}")

    builder = VectorStyleBuilder(
        str(source), "layers.gpkg", capture_layer_styles(layers)
    )
    files = write_style_files(builder.prepare(), tmp_path)

    qml_zip = next(Path(path) for _, name, path, _ in files if name == "qml.zip")
    with zipfile.ZipFile(qml_zip) as archive:
        assert sorted(archive.namelist()) == ["my%20layer%2F1.qml", "water.qml"]
    style_json = next(Path(path) for _, name, path, _ in files if name == "style.json")
    style_layers = json.loads(style_json.read_text())["layers"]
    assert {layer["source-layer"] for layer in style_layers} <= {"my layer/1", "water"}
    assert style_layers


def test_raster_builder_writes_qml_and_colormap(tmp_path, qgis_application):
    source = tmp_path / "elevation.tif"
    create_raster(source)

    layer = QgsRasterLayer(str(source), "elevation", "gdal")
    assert layer.isValid()
    QgsProject.instance().addMapLayer(layer)

    builder = RasterStyleBuilder(
        str(source), "elevation.tif", capture_layer_styles([layer])
    )
    files = write_style_files(builder.prepare(), tmp_path)

    names = {name for _, name, _, _ in files}
    assert "qml.zip" in names
    assert "colormap.json" in names
    for _, name, path, _ in files:
        assert Path(path).exists()
        if name == "colormap.json":
            json.loads(Path(path).read_text())


def test_vector_builder_uses_snapshot_after_project_is_cleared(
    tmp_path, qgis_application
):
    source = tmp_path / "layers.gpkg"
    layers = open_two_vector_layers(source)
    layer_source = capture_layer_styles(layers)

    QgsProject.instance().clear()

    builder = VectorStyleBuilder(str(source), "layers.gpkg", layer_source)
    assert builder.validate_layers()
    files = write_style_files(builder.prepare(), tmp_path)

    qml_zip = next(Path(path) for _, name, path, _ in files if name == "qml.zip")
    with zipfile.ZipFile(qml_zip) as archive:
        assert {"roads.qml", "water.qml"}.issubset(archive.namelist())
    layer_source.discard()


def test_rebuilt_vector_layer_uses_rana_layer_name(tmp_path, qgis_application):
    source = tmp_path / "layers.gpkg"
    layers = open_two_vector_layers(source)
    roads = next(layer for layer in layers if layer.name() == "roads")
    roads.setName("Renamed in panel")

    layer_source = capture_layer_styles([roads])
    rebuilt = layer_source.layers[0]

    assert rebuilt.name() == "roads"
    layer_source.discard()


def test_rebuilt_raster_layer_keeps_snapshot_name(tmp_path, qgis_application):
    source = tmp_path / "elevation.tif"
    create_raster(source)
    layer = QgsRasterLayer(str(source), "Renamed in panel", "gdal")
    assert layer.isValid()

    layer_source = capture_layer_styles([layer])
    rebuilt = layer_source.layers[0]

    assert rebuilt.name() == "Renamed in panel"
    layer_source.discard()


def test_snapshot_preserves_the_captured_symbol_colour(tmp_path, qgis_application):
    from qgis.core import QgsMarkerSymbol, QgsSingleSymbolRenderer

    source = tmp_path / "layers.gpkg"
    layers = open_two_vector_layers(source)
    roads = next(layer for layer in layers if layer.name() == "roads")
    roads.setRenderer(
        QgsSingleSymbolRenderer(
            QgsMarkerSymbol.createSimple({"name": "star", "color": "255,0,0,255"})
        )
    )

    layer_source = capture_layer_styles(layers)
    QgsProject.instance().clear()

    restored = next(layer for layer in layer_source.layers if layer.name() == "roads")
    assert restored.renderer().symbol().color().name() == "#ff0000"
    layer_source.discard()


def test_raster_snapshot_survives_project_clear(tmp_path, qgis_application):
    source = tmp_path / "elevation.tif"
    create_raster(source)
    layer = QgsRasterLayer(str(source), "elevation", "gdal")
    QgsProject.instance().addMapLayer(layer)

    layer_source = capture_layer_styles([layer])
    QgsProject.instance().clear()

    builder = RasterStyleBuilder(str(source), "elevation.tif", layer_source)
    assert builder.validate_layers()
    names = {name for _, name, _, _ in write_style_files(builder.prepare(), tmp_path)}
    assert {"qml.zip", "colormap.json"}.issubset(names)
    layer_source.discard()


def test_discard_removes_the_captured_qml_directory(tmp_path, qgis_application):
    source = tmp_path / "layers.gpkg"
    layers = open_two_vector_layers(source)
    layer_source = capture_layer_styles(layers)
    qml_dir = layer_source.qml_dir
    assert qml_dir.exists()

    layer_source.discard()
    layer_source.discard()

    assert not qml_dir.exists()
    assert layer_source.layers == []


def test_make_file_style_upload_item_carries_the_layer_source(
    tmp_path, qgis_application
):
    source = tmp_path / "layers.gpkg"
    layers = open_two_vector_layers(source)
    layer_source = capture_layer_styles(layers)

    item = make_file_style_upload_item(
        "descriptor",
        DataType.vector,
        str(source),
        "file layers.gpkg",
        layer_source,
        project_id="project",
    )

    assert item.layer_source is layer_source


def test_prepare_style_item_captures_missing_layer_on_the_item(
    tmp_path, qgis_application
):
    source = tmp_path / "layers.gpkg"
    item = make_file_style_upload_item(
        "descriptor",
        DataType.vector,
        str(source),
        "file layers.gpkg",
        capture_layer_styles([]),
    )

    prepared = prepare_style_item(item)

    assert prepared.style is None
    assert prepared.error == "Layer not found for file layers.gpkg"


def test_upload_task_writes_prepared_style_and_reports_failures(
    tmp_path, qgis_application
):
    from rana_qgis_plugin.workers.styling import PreparedStyle

    uploaded: list[dict[str, bytes]] = []

    def capture(files: list) -> None:
        uploaded.append({name: Path(path).read_bytes() for _, name, path, _ in files})

    good = PreparedStyleItem(
        "good",
        capture,
        style=PreparedStyle(
            qml_files={"roads.qml": b"<qgis/>"},
            json_files=[("style", {"version": 8})],
            png_files=[("sprite", b"\x89PNG")],
        ),
    )
    bad = PreparedStyleItem("bad", capture, error="conversion broke")
    task = StyleUploadTask([good, bad])
    failures: list[tuple[str, str]] = []
    task.item_failed.connect(lambda name, error: failures.append((name, error)))

    assert task.run() is False

    assert failures == [("bad", "conversion broke")]
    (files,) = uploaded
    assert list(files) == ["qml.zip", "style.json", "sprite.png"]
    with zipfile.ZipFile(io.BytesIO(files["qml.zip"])) as archive:
        assert archive.read("roads.qml") == b"<qgis/>"
    assert json.loads(files["style.json"]) == {"version": 8}
    assert files["sprite.png"] == b"\x89PNG"


def test_upload_task_stores_upload_results_per_item_index(tmp_path, qgis_application):
    from rana_qgis_plugin.workers.styling import PreparedStyle

    def style() -> PreparedStyle:
        return PreparedStyle(qml_files={"roads.qml": b"<qgis/>"})

    ok_first = PreparedStyleItem("first", lambda files: "id-1", style=style())
    failing = PreparedStyleItem("bad", lambda files: "never", error="broke")
    ok_last = PreparedStyleItem("last", lambda files: "id-3", style=style())
    task = StyleUploadTask([ok_first, failing, ok_last])

    assert task.run() is False

    assert task.results == {0: "id-1", 2: "id-3"}
    assert task.failed_items == [("bad", "broke")]


def test_style_change_watching_tracks_ids_and_stops(qgis_application):
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "watched", "memory")
    task = StyleUploadTask([])
    connections = Loader.watch_style_changes(task, [layer])

    layer.styleChanged.emit()
    assert task.style_changed_ids == {layer.id()}

    Loader.stop_watching_style_changes(connections)
    task.style_changed_ids.clear()
    layer.styleChanged.emit()
    assert task.style_changed_ids == set()


def test_clear_unchanged_style_dirty_skips_changed_and_removed_layers(
    qgis_application,
):
    changed = QgsVectorLayer("Point?crs=EPSG:4326", "changed", "memory")
    unchanged = QgsVectorLayer("Point?crs=EPSG:4326", "unchanged", "memory")
    changed.setCustomProperty("rana/style_dirty", True)
    unchanged.setCustomProperty("rana/style_dirty", True)
    task = StyleUploadTask([])
    task.style_changed_ids.add(changed.id())
    QgsProject.instance().addMapLayer(unchanged)

    Loader.clear_unchanged_style_dirty(task, [changed, unchanged])

    assert changed.customProperty("rana/style_dirty") is True
    assert not unchanged.customProperty("rana/style_dirty", False)

    removed_id = unchanged.id()
    QgsProject.instance().removeMapLayer(removed_id)
    Loader.clear_unchanged_style_dirty(task, [changed, unchanged])
