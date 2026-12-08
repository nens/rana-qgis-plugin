from pathlib import Path
from unittest.mock import patch

import pytest
from qgis.core import QgsMapLayerType, QgsProject, QgsRasterLayer

from rana_qgis_plugin.layer_management.layer_manager import (
    RanaFileLayerRef,
    RanaPublicationLayerRef,
)
from rana_qgis_plugin.loader import Loader
from rana_qgis_plugin.utils.data_models import (
    DataType,
    PathSegment,
    PublicationOpenKind,
    RanaPublicationFileData,
)
from rana_qgis_plugin.utils.qgis import get_qml_path_for_raster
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


def make_file_data(style_id: str | None = None) -> RanaPublicationFileData:
    return RanaPublicationFileData(
        file=FILE_ITEM,
        data_type=DataType.vector,
        file_tree=FILE_TREE,
        display_name="Roads",
        style_id=style_id,
        layer_in_file="points",
    )


def test_open_publication_layer(tmp_path: Path, qgis_application):
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    file_data = make_file_data()
    captured = {}

    def fake_download_and_open(self, request, callback, context):
        captured["context"] = context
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
    ):
        loader.open_publication_layer(
            PROJECT,
            PUBLICATION,
            PUBLICATION_VERSION,
            file_data,
            PublicationOpenKind.VECTOR_LAYER,
        )

    assert isinstance(captured["context"], PublicationFileDownloadContext)
    layers = list(project.mapLayers().values())
    assert len(layers) == 1
    layer = layers[0]
    assert layer.name() == "Roads"
    assert layer.readOnly()
    assert layer.customProperty("rana/publication_id") == "pub-1"
    assert layer.customProperty("rana/publication_node_path") == "map:1/0:Folder/Roads"
    assert layer.customProperty("rana/file_id") == "roads/roads.gpkg"
    assert layer.customProperty("rana/descriptor_id") == "desc-1"
    assert layer.customProperty("rana/layer_in_file") == "points"
    assert RanaFileLayerRef.from_layer(layer) is None
    group = project.layerTreeRoot().findGroup("Project")
    assert group is not None
    assert group.findLayer(layer.id()) is not None
    project.clear()


def test_open_publication_layers_in_same_named_sibling_folders_stay_separate(
    tmp_path: Path, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader = Loader(None)
    map_segment = PathSegment("map:1", "Map")
    contexts = []

    def fake_download_and_open(self, request, callback, context):
        contexts.append(context)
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
    ):
        for index in (0, 1):
            file_data = make_file_data()
            file_data.file_tree = [map_segment, PathSegment(f"{index}:Foo", "Foo")]
            loader.open_publication_layer(
                PROJECT,
                PUBLICATION,
                PUBLICATION_VERSION,
                file_data,
                PublicationOpenKind.VECTOR_LAYER,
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
    assert contexts[0].local_file_path != contexts[1].local_file_path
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
        file_tree=FILE_TREE,
        display_name="Dem",
        style_id=None,
        layer_in_file=None,
    )
    captured = {}

    def fake_download_and_open(self, request, callback, context):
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
        loader.open_publication_layer(
            PROJECT,
            PUBLICATION,
            PUBLICATION_VERSION,
            file_data,
            PublicationOpenKind.RASTER,
        )

    assert isinstance(captured["context"], PublicationFileDownloadContext)
    layers = list(project.mapLayers().values())
    assert len(layers) == 1
    layer = layers[0]
    assert layer.type() == QgsMapLayerType.RasterLayer
    assert layer.name() == "Dem"
    assert layer.customProperty("rana/publication_id") == "pub-1"
    assert layer.customProperty("rana/publication_node_path") == "map:1/0:Folder/Dem"
    assert layer.customProperty("rana/file_id") == "dem/dem.tif"
    assert layer.customProperty("rana/descriptor_id") == "desc-2"
    assert layer.customProperty("rana/layer_in_file") is None
    group = project.layerTreeRoot().findGroup("Project")
    assert group.findLayer(layer.id()) is not None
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
        file_tree=FILE_TREE,
        display_name="Dem",
        style_id=None,
        layer_in_file=None,
    )

    def fake_download_and_open(self, request, callback, context):
        local_path = context.local_file_path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        create_test_raster(local_path)
        get_qml_path_for_raster(local_path).write_text(
            '<qgis><rasterrenderer type="singlebandgray"/></qgis>'
        )
        callback(str(local_path), request.project, request.file_item)

    with (
        patch(
            "rana_qgis_plugin.utils.local_paths.rana_cache_dir",
            return_value=str(tmp_path / "cache"),
        ),
        patch.object(Loader, "download_and_open", fake_download_and_open),
    ):
        loader.open_publication_layer(
            PROJECT,
            PUBLICATION,
            PUBLICATION_VERSION,
            file_data,
            PublicationOpenKind.RASTER,
        )

    layer = next(iter(project.mapLayers().values()))
    assert layer.renderer().type() == "singlebandgray"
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
        file_tree=FILE_TREE,
        display_name="Run 1",
        layer_in_file=layer_in_file,
    )


def test_open_publication_layer_streams_scenario_from_wms(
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
        loader.open_publication_layer(
            PROJECT,
            PUBLICATION,
            PUBLICATION_VERSION,
            make_scenario_file_data(),
            PublicationOpenKind.SCENARIO_WMS,
        )

    download.assert_not_called()
    assert built == [("https://example.test/wms", "velocity")]
    layer = project.mapLayersByName("Velocity (Max velocity)")[0]
    assert RanaPublicationLayerRef.from_layer(layer) == RanaPublicationLayerRef(
        project_id="project",
        publication_id="pub-1",
        file_id="scenarios/run-1",
        node_path="map:1/0:Folder/Run 1",
        descriptor_id="desc-1",
        layer_in_file="velocity",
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
def test_open_publication_layer_with_unhandled_open_kind_warns(
    open_kind, qgis_application
):
    project = QgsProject.instance()
    project.clear()
    loader, communication = make_loader()

    with patch.object(loader, "download_and_open") as download:
        loader.open_publication_layer(
            PROJECT, PUBLICATION, PUBLICATION_VERSION, make_file_data(), open_kind
        )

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
        "map_1",
    )
