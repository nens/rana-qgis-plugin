from pathlib import Path
from unittest.mock import patch

from qgis.core import QgsProject

from rana_qgis_plugin.layer_management.layer_manager import get_rana_refs
from rana_qgis_plugin.loader import Loader
from rana_qgis_plugin.utils.data_models import DataType, RanaPublicationFileData
from rana_qgis_plugin.workers.download import PublicationFileDownloadContext
from tests.loader.test_open import create_test_vector

PROJECT = {"id": "project", "name": "Project", "slug": "project-slug"}
PUBLICATION = {"id": "pub-1", "name": "Pub"}
PUBLICATION_VERSION = {"publication_id": "pub-1", "version": 3}
FILE_ITEM = {
    "id": "roads/roads.gpkg",
    "data_type": "vector",
    "descriptor_id": "desc-1",
}


def make_file_data(style_id: str | None = None) -> RanaPublicationFileData:
    return RanaPublicationFileData(
        file=FILE_ITEM,
        data_type=DataType.vector,
        file_tree=["Map", "Folder"],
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
            PROJECT, PUBLICATION, PUBLICATION_VERSION, file_data
        )

    assert isinstance(captured["context"], PublicationFileDownloadContext)
    layers = list(project.mapLayers().values())
    assert len(layers) == 1
    layer = layers[0]
    assert layer.name() == "Roads"
    assert layer.readOnly()
    assert layer.customProperty("rana/publication_id") == "pub-1"
    assert layer.customProperty("rana/publication_node_path") == "Map/Folder/Roads"
    assert layer.customProperty("rana/file_id") == "roads/roads.gpkg"
    assert layer.customProperty("rana/descriptor_id") == "desc-1"
    assert layer.customProperty("rana/layer_in_file") == "points"
    assert get_rana_refs(layer) is None
    group = project.layerTreeRoot().findGroup("Project")
    assert group is not None
    assert group.findLayer(layer.id()) is not None
    project.clear()
