from qgis.core import QgsVectorLayer

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.layer_management.layer_dirty_flags import STYLE_DIRTY_PROPERTY
from rana_qgis_plugin.layer_management.layer_manager import (
    RanaPublicationLayerRef,
    set_rana_refs,
)
from rana_qgis_plugin.layer_management.layer_tree_menu import (
    LayerTreeMenuProvider,
    capture_publication_style_items,
)
from rana_qgis_plugin.layer_management.sync_lock import LayerLockRegistry
from rana_qgis_plugin.utils.data_models import (
    DataType,
    PublicationStyleTarget,
    StyleUploadItem,
)
from rana_qgis_plugin.workers.style_layers import LiveLayerSource, SnapshotLayerSource


class FakeInterface:
    def mainWindow(self):
        return None


class RecordingLoader:
    def __init__(self):
        self.style_calls = []
        self.publication_calls = []

    def upload_styles(self, items):
        self.style_calls.append(items)
        return "file-task"

    def sync_publication_styles(self, items):
        self.publication_calls.append(items)


def make_publication_layer(
    name: str, node_path: str, version: int | None, dirty: bool = True
) -> QgsVectorLayer:
    layer = QgsVectorLayer("Point?crs=EPSG:4326", name, "memory")
    set_rana_refs(
        layer,
        RanaPublicationLayerRef(
            project_id="project",
            publication_id="pub",
            file_id=f"file-{name}",
            node_path=node_path,
        ),
    )
    if version is not None:
        layer.setCustomProperty("rana/publication_version", version)
    layer.setCustomProperty(STYLE_DIRTY_PROPERTY, dirty)
    return layer


def test_capture_creates_one_item_per_dirty_publication_layer(qgis_application):
    first = make_publication_layer("first", "0:first", 3)
    second = make_publication_layer("second", "1:second", 4)

    items = capture_publication_style_items([first, second])

    assert [item.publication for item in items] == [
        PublicationStyleTarget("pub", 3, "0:first"),
        PublicationStyleTarget("pub", 4, "1:second"),
    ]
    assert all(item.project_id == "project" for item in items)
    assert all(isinstance(item.layer_source, LiveLayerSource) for item in items)
    assert items[0].layer_source.layers == [first]
    assert items[0].file_ref_str == "publication pub 0:first"


def test_capture_skips_clean_layers_and_layers_without_opened_version(
    qgis_application,
):
    clean = make_publication_layer("clean", "0:clean", 3, dirty=False)
    unopened = make_publication_layer("unopened", "1:unopened", None)
    dirty = make_publication_layer("dirty", "2:dirty", 5)

    items = capture_publication_style_items([clean, unopened, dirty])

    assert [item.publication.node_path for item in items] == ["2:dirty"]


def test_capture_for_close_snapshots_layer_styles(qgis_application):
    layer = make_publication_layer("closing", "0:closing", 3)

    items = capture_publication_style_items([layer], for_close=True)

    assert isinstance(items[0].layer_source, SnapshotLayerSource)
    items[0].layer_source.discard()


def test_dispatch_routes_publication_items_to_publication_sync_and_file_items_to_upload(
    qgis_application,
):
    loader = RecordingLoader()
    provider = LayerTreeMenuProvider(
        FakeInterface(), LayerLockRegistry(), ApiErrorSignals(), loader=loader
    )
    publication_layer = make_publication_layer("pub", "0:pub", 3)
    publication_item = capture_publication_style_items([publication_layer])[0]
    file_item = StyleUploadItem(
        data_type=DataType.vector,
        local_file_path="file.gpkg",
        file_ref_str="file desc",
        upload_func=lambda files: None,
        project_id="project",
        descriptor_id="desc",
    )

    task = provider.dispatch_style_items([publication_item, file_item])

    assert task == "file-task"
    assert loader.publication_calls == [[publication_item]]
    assert loader.style_calls == [[file_item]]
