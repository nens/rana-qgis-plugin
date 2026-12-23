from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from qgis.core import QgsMapLayerType, QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtGui import QColor

from rana_qgis_plugin.layer_management.layer_dirty_flags import is_style_dirty
from rana_qgis_plugin.layer_management.layer_manager import (
    RanaFileLayerRef,
    RanaPublicationLayerRef,
)
from rana_qgis_plugin.loader import Loader
from rana_qgis_plugin.utils.data_models import (
    DataType,
    OpenPublicationLayerRequest,
    PathSegment,
    PublicationOpenKind,
    RanaPublicationFileData,
)
from rana_qgis_plugin.workers.download import PublicationFileDownloadContext
from tests.loader.test_open import create_test_raster, create_test_vector

from .helpers import make_loader

PROJECT = {"id": "project", "name": "Project", "slug": "project-slug"}
PUBLICATION = {"id": "pub-1", "name": "Pub"}
PUBLICATION_VERSION = {"publication_id": "pub-1", "version": 3}
FILE_TREE = [PathSegment("map:1", "Map"), PathSegment("0:Folder", "Folder")]
FILE_ITEM = {
    "id": "roads/roads.gpkg",
    "data_type": "vector",
    "descriptor_id": "desc-1",
}


def open_request(
    file_data: RanaPublicationFileData, open_kind: PublicationOpenKind | None
) -> OpenPublicationLayerRequest:
    return OpenPublicationLayerRequest(
        PROJECT, PUBLICATION, PUBLICATION_VERSION, file_data, open_kind
    )


def make_file_data(style_id: str | None = None) -> RanaPublicationFileData:
    return RanaPublicationFileData(
        file=FILE_ITEM,
        data_type=DataType.vector,
        parent_segments=FILE_TREE,
        layer_segment=PathSegment("0:Roads", "Roads"),
        display_name="Roads",
        style_id=style_id,
        layer_in_file="points",
    )


def test_open_publication_layers_opens_vector(tmp_path: Path, qgis_application):
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    file_data = make_file_data()
    captured = {}

    def fake_download_and_open(self, request, callback, context, lock_key=None):
        captured["context"] = context
        context.prepare()
        local_path = context.local_file_path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        create_test_vector(local_path)
        callback(str(local_path), request.project, request.file_item)

    with (
        patch(
            "rana_qgis_plugin.utils.local_paths.rana_cache_dir",
            return_value=str(tmp_path / "cache"),
        ),
        patch.object(Loader, "download_and_open", fake_download_and_open),
        patch(
            "rana_qgis_plugin.workers.download.get_tenant_file_descriptor",
            return_value={"meta": {"layers": [{"id": "points", "name": "points"}]}},
        ),
    ):
        loader.open_publication_layers(
            [open_request(file_data, PublicationOpenKind.VECTOR_LAYER)]
        )

    assert isinstance(captured["context"], PublicationFileDownloadContext)
    layers = list(project.mapLayers().values())
    assert len(layers) == 1
    layer = layers[0]
    assert layer.name() == "Roads"
    assert layer.readOnly()
    assert layer.customProperty("rana/publication_id") == "pub-1"
    assert (
        layer.customProperty("rana/publication_node_path") == "map:1/0:Folder/0:Roads"
    )
    assert layer.customProperty("rana/file_id") == "roads/roads.gpkg"
    assert layer.customProperty("rana/descriptor_id") == "desc-1"
    assert layer.customProperty("rana/layer_in_file") == "points"
    assert RanaFileLayerRef.from_layer(layer) is None
    group = project.layerTreeRoot().findGroup("Project")
    assert group is not None
    assert group.findLayer(layer.id()) is not None
    project.clear()


def test_open_publication_vector_uses_descriptor_layer_name(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader, _ = make_loader()
    file_data = make_file_data()
    file_data.layer_in_file = "id-1"

    def fake_download_and_open(self, request, callback, context, lock_key=None):
        context.prepare()
        local_path = context.local_file_path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        create_gpkg(local_path, "pipes")
        callback(str(local_path), request.project, request.file_item)

    with (
        patch(
            "rana_qgis_plugin.utils.local_paths.rana_cache_dir",
            return_value=str(tmp_path / "cache"),
        ),
        patch.object(Loader, "download_and_open", fake_download_and_open),
        patch(
            "rana_qgis_plugin.workers.download.get_tenant_file_descriptor",
            return_value={"meta": {"layers": [{"id": "id-1", "name": "pipes"}]}},
        ),
    ):
        loader.open_publication_layers(
            [open_request(file_data, PublicationOpenKind.VECTOR_LAYER)]
        )

    layer = next(iter(project.mapLayers().values()))
    assert "layername=pipes" in layer.source()
    assert layer.customProperty("rana/layer_in_file") == "id-1"
    project.clear()


def test_open_publication_vector_with_unknown_descriptor_layer_warns(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader, communication = make_loader()

    def fake_download_and_open(self, request, callback, context, lock_key=None):
        context.prepare()
        local_path = context.local_file_path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        create_gpkg(local_path, "pipes")
        callback(str(local_path), request.project, request.file_item)

    with (
        patch(
            "rana_qgis_plugin.utils.local_paths.rana_cache_dir",
            return_value=str(tmp_path / "cache"),
        ),
        patch.object(Loader, "download_and_open", fake_download_and_open),
        patch(
            "rana_qgis_plugin.workers.download.get_tenant_file_descriptor",
            return_value={"meta": {"layers": [{"id": "other", "name": "pipes"}]}},
        ),
    ):
        loader.open_publication_layers([make_layer_request("id-1")])

    assert project.mapLayers() == {}
    assert project.layerTreeRoot().findGroup("Project") is None
    communication.bar_warn.assert_called_once_with(
        "Layer id-1 not found in file roads/roads.gpkg."
    )
    project.clear()


def test_open_publication_layers_in_same_named_sibling_folders_stay_separate(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    map_segment = PathSegment("map:1", "Map")
    contexts = []

    def fake_download_and_open(self, request, callback, context, lock_key=None):
        contexts.append(context)
        context.prepare()
        local_path = context.local_file_path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        create_test_vector(local_path)
        callback(str(local_path), request.project, request.file_item)

    with (
        patch(
            "rana_qgis_plugin.utils.local_paths.rana_cache_dir",
            return_value=str(tmp_path / "cache"),
        ),
        patch.object(Loader, "download_and_open", fake_download_and_open),
        patch(
            "rana_qgis_plugin.workers.download.get_tenant_file_descriptor",
            return_value={"meta": {"layers": [{"id": "points", "name": "points"}]}},
        ),
    ):
        for index in (0, 1):
            file_data = make_file_data()
            file_data.parent_segments = [
                map_segment,
                PathSegment(f"{index}:Foo", "Foo"),
            ]
            loader.open_publication_layers(
                [open_request(file_data, PublicationOpenKind.VECTOR_LAYER)]
            )

    map_group = project.layerTreeRoot().findGroup("Map")
    assert map_group is not None
    folders = map_group.children()
    assert [folder.name() for folder in folders] == ["Foo", "Foo"]
    assert [folder.customProperty("rana/path_segment") for folder in folders] == [
        "0:Foo",
        "1:Foo",
    ]
    assert [len(folder.findLayers()) for folder in folders] == [1, 1]
    assert len(contexts) == 2
    project.clear()


def test_open_publication_raster_is_read_only_with_metadata(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    file_data = RanaPublicationFileData(
        file={"id": "dem/dem.tif", "data_type": "raster", "descriptor_id": "desc-2"},
        data_type=DataType.raster,
        parent_segments=FILE_TREE,
        layer_segment=PathSegment("0:Dem", "Dem"),
        display_name="Dem",
        style_id=None,
        layer_in_file=None,
    )
    captured = {}

    def fake_download_and_open(self, request, callback, context, lock_key=None):
        captured["context"] = context
        local_path = context.local_file_path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        create_test_raster(local_path)
        callback(str(local_path), request.project, request.file_item)

    with (
        patch(
            "rana_qgis_plugin.utils.local_paths.rana_cache_dir",
            return_value=str(tmp_path / "cache"),
        ),
        patch.object(Loader, "download_and_open", fake_download_and_open),
    ):
        loader.open_publication_layers(
            [open_request(file_data, PublicationOpenKind.RASTER)]
        )

    assert isinstance(captured["context"], PublicationFileDownloadContext)
    layers = list(project.mapLayers().values())
    assert len(layers) == 1
    layer = layers[0]
    assert layer.type() == QgsMapLayerType.RasterLayer
    assert layer.name() == "Dem"
    assert layer.customProperty("rana/publication_id") == "pub-1"
    assert layer.customProperty("rana/publication_node_path") == "map:1/0:Folder/0:Dem"
    assert layer.customProperty("rana/file_id") == "dem/dem.tif"
    assert layer.customProperty("rana/descriptor_id") == "desc-2"
    assert layer.customProperty("rana/layer_in_file") is None
    group = project.layerTreeRoot().findGroup("Project")
    assert group.findLayer(layer.id()) is not None
    project.clear()


def test_open_publication_raster_is_clean_until_style_changes(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    file_data = RanaPublicationFileData(
        file={"id": "dem/dem.tif", "data_type": "raster", "descriptor_id": "desc-2"},
        data_type=DataType.raster,
        parent_segments=FILE_TREE,
        layer_segment=PathSegment("0:Dem", "Dem"),
        display_name="Dem",
        style_id=None,
        layer_in_file=None,
    )

    def fake_download_and_open(self, request, callback, context, lock_key=None):
        local_path = context.local_file_path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        create_test_raster(local_path)
        callback(str(local_path), request.project, request.file_item)

    with (
        patch(
            "rana_qgis_plugin.utils.local_paths.rana_cache_dir",
            return_value=str(tmp_path / "cache"),
        ),
        patch.object(Loader, "download_and_open", fake_download_and_open),
    ):
        loader.open_publication_layers(
            [open_request(file_data, PublicationOpenKind.RASTER)]
        )

    layer = next(iter(project.mapLayers().values()))
    assert not is_style_dirty(layer)
    assert layer.customProperty("rana/data_sync_state") is None
    layer.styleChanged.emit()
    assert is_style_dirty(layer)
    project.clear()


def test_open_publication_raster_applies_style_before_metadata(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    file_data = RanaPublicationFileData(
        file={"id": "dem/dem.tif", "data_type": "raster", "descriptor_id": "desc-2"},
        data_type=DataType.raster,
        parent_segments=FILE_TREE,
        layer_segment=PathSegment("0:Dem", "Dem"),
        display_name="Dem",
        style_id=None,
        layer_in_file=None,
    )

    def fake_download_and_open(self, request, callback, context, lock_key=None):
        local_path = context.local_file_path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        create_test_raster(local_path)
        context.style_path(context.layers[0]).parent.mkdir(parents=True)
        context.style_path(context.layers[0]).write_text(
            '<qgis><rasterrenderer type="singlebandpseudocolor" band="1" opacity="1" '
            'alphaBand="-1" classificationMin="0" classificationMax="1">'
            '<rastershader><colorrampshader colorRampType="INTERPOLATED" '
            'classificationMode="1" clip="0" minimumValue="0" maximumValue="1">'
            '<item alpha="255" value="0" label="0" color="#000000"/>'
            '<item alpha="255" value="1" label="1" color="#ffffff"/>'
            "</colorrampshader></rastershader></rasterrenderer></qgis>"
        )
        callback(str(local_path), request.project, request.file_item)

    with (
        patch(
            "rana_qgis_plugin.utils.local_paths.rana_cache_dir",
            return_value=str(tmp_path / "cache"),
        ),
        patch.object(Loader, "download_and_open", fake_download_and_open),
    ):
        loader.open_publication_layers(
            [open_request(file_data, PublicationOpenKind.RASTER)]
        )

    layer = next(iter(project.mapLayers().values()))
    assert layer.renderer().type() == "singlebandpseudocolor"
    assert layer.customProperty("rana/publication_id") == "pub-1"
    assert layer.customProperty("rana/publication_id") == "pub-1"
    project.clear()


SCENARIO_FILE_ITEM = {
    "id": "scenarios/run-1",
    "data_type": "scenario",
    "descriptor_id": "desc-1",
}
SCENARIO_DESCRIPTOR = {
    "links": [{"rel": "wms", "href": "https://example.test/wms"}],
    "meta": {
        "layers": [
            {"code": "depth", "name": "Depth", "label": "Max depth"},
            {"code": "velocity", "name": "Velocity", "label": "Max velocity"},
        ]
    },
}


def make_scenario_file_data(
    layer_in_file: str | None = "velocity",
) -> RanaPublicationFileData:
    return RanaPublicationFileData(
        file=SCENARIO_FILE_ITEM,
        data_type=DataType.scenario,
        parent_segments=FILE_TREE,
        layer_segment=PathSegment("0:Run 1", "Run 1"),
        display_name="Run 1",
        layer_in_file=layer_in_file,
    )


def test_open_publication_layers_streams_scenario_from_wms(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader, communication = make_loader()
    built = []

    def fake_build_wms_layer(href, layer_info):
        built.append((href, layer_info["code"]))
        raster_path = tmp_path / f"{layer_info['code']}.tif"
        create_test_raster(raster_path)
        return QgsRasterLayer(
            str(raster_path), f"{layer_info['name']} ({layer_info['label']})"
        )

    with (
        patch(
            "rana_qgis_plugin.loader.get_tenant_file_descriptor",
            return_value=SCENARIO_DESCRIPTOR,
        ),
        patch(
            "rana_qgis_plugin.layer_management.layer_manager.build_wms_layer",
            side_effect=fake_build_wms_layer,
        ),
        patch.object(loader, "download_and_open") as download,
    ):
        loader.open_publication_layers(
            [open_request(make_scenario_file_data(), PublicationOpenKind.SCENARIO_WMS)]
        )

    download.assert_not_called()
    assert built == [("https://example.test/wms", "velocity")]
    layer = project.mapLayersByName("Velocity (Max velocity)")[0]
    assert RanaPublicationLayerRef.from_layer(layer) == RanaPublicationLayerRef(
        project_id="project",
        publication_id="pub-1",
        file_id="scenarios/run-1",
        node_path="map:1/0:Folder/0:Run 1",
        descriptor_id="desc-1",
        layer_in_file="velocity",
        project_name="Project",
    )
    publication_group = project.layerTreeRoot().findGroup("Pub")
    assert publication_group is not None
    assert publication_group.findLayer(layer.id()) is not None
    communication.bar_error.assert_not_called()
    project.clear()


def test_open_publication_scenario_wms_does_not_open_unknown_layer(
    qgis_application,
):
    project = QgsProject.instance()
    project.clear()
    loader, communication = make_loader()

    with patch(
        "rana_qgis_plugin.loader.get_tenant_file_descriptor",
        return_value=SCENARIO_DESCRIPTOR,
    ):
        assert (
            loader.open_publication_scenario_wms(
                PROJECT,
                PUBLICATION,
                PUBLICATION_VERSION,
                make_scenario_file_data("missing"),
            )
            is False
        )

    communication.bar_warn.assert_called_once_with(
        "No WMS layer missing found for Run 1."
    )
    assert project.mapLayers() == {}
    project.clear()


@pytest.mark.parametrize("open_kind", [None, "kind_without_implementation"])
def test_open_publication_layers_with_unhandled_open_kind_warns(
    open_kind, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader, communication = make_loader()

    with patch.object(loader, "download_and_open") as download:
        loader.open_publication_layers([open_request(make_file_data(), open_kind)])

    download.assert_not_called()
    communication.bar_warn.assert_called_once_with(
        "Opening Roads from a publication is not supported."
    )
    assert project.mapLayers() == {}
    project.clear()


def test_publication_cache_path_has_readable_unique_publication_folder(tmp_path: Path):
    def local_path(publication_name: str, publication_id: str) -> Path:
        context = PublicationFileDownloadContext(
            "project-slug",
            {"publication_id": publication_id, "version": 3},
            [make_file_data()],
            publication_name,
        )
        return context.local_file_path

    with patch(
        "rana_qgis_plugin.utils.local_paths.rana_cache_dir",
        return_value=str(tmp_path / "cache"),
    ):
        first = local_path("Pub", "pub-1")
        second = local_path("Pub", "pub-2")

    assert first != second
    assert first.relative_to(tmp_path / "cache").parts[:4] == (
        "project-slug",
        "publications",
        "Pub_pub-1",
        "files",
    )


def create_gpkg(path: Path, *layer_names: str) -> None:
    from osgeo import ogr, osr

    dataset = ogr.GetDriverByName("GPKG").CreateDataSource(str(path))
    spatial_ref = osr.SpatialReference()
    spatial_ref.ImportFromEPSG(4326)
    for name in layer_names:
        dataset.CreateLayer(name, spatial_ref, ogr.wkbPoint)
    dataset = None


def make_layer_request(
    layer_in_file: str,
    folder: str = "Folder",
    file_id: str = "roads/roads.gpkg",
) -> OpenPublicationLayerRequest:
    file_data = RanaPublicationFileData(
        file={**FILE_ITEM, "id": file_id},
        data_type=DataType.vector,
        parent_segments=[
            PathSegment("map:1", "Map"),
            PathSegment(f"0:{folder}", folder),
        ],
        layer_segment=PathSegment(f"0:{layer_in_file}", layer_in_file),
        display_name=layer_in_file,
        layer_in_file=layer_in_file,
    )
    return open_request(file_data, PublicationOpenKind.VECTOR_LAYER)


def write_vector_style(path: Path, color: str) -> None:
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "style", "memory")
    layer.renderer().symbol().setColor(QColor(color))
    path.parent.mkdir(parents=True, exist_ok=True)
    layer.saveNamedStyle(str(path))


@contextmanager
def fake_downloads(tmp_path: Path, *layer_names: str, style_colors: tuple = ()):
    """Replace the download by writing a geopackage; yields the downloads made.

    The download writes a style in the given colour for each layer of the
    download, in order, at the layer's style path.
    """
    downloads = []

    def fake_download_and_open(self, request, callback, context, lock_key=None):
        downloads.append((context, lock_key))
        context.prepare()
        local_path = context.local_file_path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        create_gpkg(local_path, *layer_names)
        for layer, color in zip(context.layers, style_colors):
            write_vector_style(context.style_path(layer), color)
        callback(str(local_path), request.project, request.file_item)

    with (
        patch(
            "rana_qgis_plugin.utils.local_paths.rana_cache_dir",
            return_value=str(tmp_path / "cache"),
        ),
        patch.object(Loader, "download_and_open", fake_download_and_open),
        patch(
            "rana_qgis_plugin.workers.download.get_tenant_file_descriptor",
            side_effect=lambda descriptor_id: {
                "meta": {
                    "layers": [
                        {"id": layer_name, "name": layer_name}
                        for layer_name in layer_names
                    ]
                    + [{"id": "missing", "name": "missing"}]
                }
            },
        ),
    ):
        yield downloads


def test_open_publication_layers_downloads_a_shared_file_once(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader, communication = make_loader()
    requests = [make_layer_request(name) for name in ("roads", "rivers", "lakes")]

    with fake_downloads(tmp_path, "roads", "rivers", "lakes") as downloads:
        loader.open_publication_layers(requests)

    assert len(downloads) == 1
    assert [layer.layer_in_file for layer in downloads[0][0].layers] == [
        "roads",
        "rivers",
        "lakes",
    ]
    project.clear()


def test_open_publication_layers_downloads_same_file_in_two_folders_once(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader, _ = make_loader()
    requests = [make_layer_request("roads", "A"), make_layer_request("roads", "B")]

    with fake_downloads(
        tmp_path, "roads", style_colors=("#ff0000", "#0000ff")
    ) as downloads:
        loader.open_publication_layers(requests)

    assert len(downloads) == 1
    colors = {
        layer.customProperty("rana/publication_node_path"): layer.renderer()
        .symbol()
        .color()
        .name()
        for layer in project.mapLayers().values()
    }
    assert colors == {
        "map:1/0:A/0:roads": "#ff0000",
        "map:1/0:B/0:roads": "#0000ff",
    }
    project.clear()


def test_open_publication_layers_reports_layer_that_cannot_open_and_opens_rest(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader, communication = make_loader()
    requests = [make_layer_request("missing"), make_layer_request("roads")]

    with fake_downloads(tmp_path, "roads"):
        loader.open_publication_layers(requests)

    assert [layer.name() for layer in project.mapLayers().values()] == ["roads"]
    communication.bar_error.assert_called_once_with("Could not open missing.")
    project.clear()


def test_open_publication_layers_ten_files_with_many_layers_opens_without_prompt(
    qgis_application,
):
    loader, communication = make_loader()
    requests = [
        make_layer_request(name, file_id=f"file-{i}")
        for i in range(10)
        for name in ("a", "b")
    ]

    with patch.object(loader, "download_and_open") as download:
        loader.open_publication_layers(requests)

    assert download.call_count == 10
    communication.ask.assert_not_called()


@pytest.mark.parametrize(
    ("confirm", "expected_downloads"),
    [(False, 0), (True, 11)],
    ids=["cancel-opens-nothing", "confirm-opens-all"],
)
def test_open_publication_layers_over_limit_prompts_and_respects_answer(
    qgis_application, confirm, expected_downloads
):
    loader, communication = make_loader()
    communication.ask.return_value = confirm
    requests = [make_layer_request("a", file_id=f"file-{i}") for i in range(11)]

    with patch.object(loader, "download_and_open") as download:
        loader.open_publication_layers(requests)

    communication.ask.assert_called_once()
    assert download.call_count == expected_downloads
