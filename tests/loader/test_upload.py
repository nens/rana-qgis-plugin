import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from qgis.core import (
    QgsApplication,
    QgsCoordinateTransformContext,
    QgsProject,
    QgsRasterLayer,
    QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication

from rana_qgis_plugin.layer_management.layer_dirty_flags import (
    DATA_FINGERPRINT_PROPERTY,
    DATA_SYNC_STATE_PROPERTY,
    STYLE_DIRTY_PROPERTY,
    attach_style_dirty_tracking,
    is_style_dirty,
)
from rana_qgis_plugin.layer_management.layer_manager import (
    RanaFileLayerRef,
    RanaPublicationLayerRef,
    opened_publication_version,
    set_rana_refs,
)
from rana_qgis_plugin.layer_management.layer_sync_state import LayerSyncState
from rana_qgis_plugin.layer_management.raster_dirty_evaluator import (
    capture_raster_baseline,
    evaluate_raster_data_dirty,
)
from rana_qgis_plugin.layer_management.sync_lock import sync_key
from rana_qgis_plugin.loader import Loader, UploadChoice
from rana_qgis_plugin.utils.api import ConflictError
from rana_qgis_plugin.utils.data_models import (
    DataType,
    PublicationStyleTarget,
    PublicationSyncContext,
    StyleUploadItem,
)
from rana_qgis_plugin.workers.style_layers import capture_layer_styles
from rana_qgis_plugin.workers.styling import StyleUploadTask
from rana_qgis_plugin.workers.upload import UploadJob, UploadPreparationResult
from tests.layer_management.sync_prompt_helpers import FakeLayerSource


def make_loader():
    communication = MagicMock()
    return Loader(communication), communication


@pytest.fixture
def no_commit_message_dialog():
    class FakeCommitMessageDialog:
        def __init__(self, parent=None):
            pass

        def exec(self):
            return None

        def message(self):
            return None

    with patch("rana_qgis_plugin.loader.CommitMessageDialog", FakeCommitMessageDialog):
        yield


def wait_for(condition, timeout=3.0):
    """Process Qt events until condition is true or timeout expires."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.05)
    return False


def create_test_raster(path: Path) -> None:
    """Create a tiny valid GeoTIFF for exercising real QGIS raster layers."""
    from osgeo import gdal

    path.parent.mkdir(parents=True, exist_ok=True)
    dataset = gdal.GetDriverByName("GTiff").Create(str(path), 2, 2, 1, gdal.GDT_Byte)
    dataset.GetRasterBand(1).WriteRaster(0, 0, 2, 2, b"\x00" * 4)
    dataset = None


def test_upload_files_with_no_jobs(no_commit_message_dialog):
    loader, communication = make_loader()
    path = "/tmp/file.tif"
    with (
        patch(
            "rana_qgis_plugin.loader.QFileDialog.getOpenFileNames",
            return_value=([path], ""),
        ),
        patch(
            "rana_qgis_plugin.loader.prepare_new_file_upload",
            return_value=UploadPreparationResult(None),
        ),
        patch("rana_qgis_plugin.loader.QgsApplication.taskManager") as manager,
    ):
        loader.upload_files({"id": "project"}, "folder")
    manager.assert_not_called()
    communication.custom_ask.assert_not_called()


@pytest.mark.parametrize(
    "prep_result",
    [
        UploadPreparationResult(
            None, "conflict", conflict_path="foo/bar", exact_conflict=True
        ),
        UploadPreparationResult(None, "error", conflict_path="", exact_conflict=False),
    ],
)
def test_upload_files_abort_on_problems(prep_result, no_commit_message_dialog):
    loader, communication = make_loader()
    communication.custom_ask.return_value = "Abort"
    with (
        patch(
            "rana_qgis_plugin.loader.QFileDialog.getOpenFileNames",
            return_value=(["/tmp/file.tif"], ""),
        ),
        patch(
            "rana_qgis_plugin.loader.prepare_new_file_upload",
            return_value=prep_result,
        ),
        patch("rana_qgis_plugin.loader.QgsApplication.taskManager") as manager,
    ):
        loader.upload_files({"id": "project"}, "folder")
    manager.assert_not_called()


@pytest.mark.parametrize("upload_choice", [UploadChoice.OVERWRITE, UploadChoice.SKIP])
def test_upload_files_case_conflict_overwrite(
    tmp_path, upload_choice, no_commit_message_dialog
):
    loader, communication = make_loader()
    communication.custom_ask.return_value = upload_choice.value

    case_result = UploadPreparationResult(
        None,
        "A case-insensitive conflict exists.",
        conflict_path="folder/FILE.tif",
    )
    prepared_job = UploadJob("project", tmp_path / "file.tif", "url", {})

    with (
        patch(
            "rana_qgis_plugin.loader.QFileDialog.getOpenFileNames",
            return_value=([str(tmp_path / "file.tif")], ""),
        ),
        patch(
            "rana_qgis_plugin.loader.prepare_new_file_upload",
            side_effect=[case_result, UploadPreparationResult(prepared_job)],
        ) as prepare,
        patch("rana_qgis_plugin.loader.FileUploadTask") as task_class,
        patch(
            "rana_qgis_plugin.loader.QgsApplication.taskManager",
            return_value=MagicMock(),
        ),
    ):
        loader.upload_files({"id": "project"}, "folder")
    communication.custom_ask.assert_called_once()
    if upload_choice == UploadChoice.OVERWRITE:
        assert prepare.call_count == 2
        task_class.assert_called_once_with([prepared_job])
    else:
        assert prepare.call_count == 1
        task_class.assert_not_called()


def test_upload_files_collects_multiple_jobs(no_commit_message_dialog):
    loader, _ = make_loader()
    first = UploadJob("project", Path("first.tif"), "url1", {})
    second = UploadJob("project", Path("second.tif"), "url2", {})
    task_manager = MagicMock()
    with (
        patch(
            "rana_qgis_plugin.loader.QFileDialog.getOpenFileNames",
            return_value=(["/tmp/first.tif", "/tmp/second.tif"], ""),
        ),
        patch(
            "rana_qgis_plugin.loader.prepare_new_file_upload",
            side_effect=[
                UploadPreparationResult(first),
                UploadPreparationResult(second),
            ],
        ),
        patch("rana_qgis_plugin.loader.FileUploadTask") as task_class,
        patch(
            "rana_qgis_plugin.loader.QgsApplication.taskManager",
            return_value=task_manager,
        ),
    ):
        loader.upload_files({"id": "project"}, "folder")
    task_class.assert_called_once_with([first, second])
    task_manager.addTask.assert_called_once_with(task_class.return_value)


def test_upload_files_collects_multiple_jobs_abort(no_commit_message_dialog):
    loader, communication = make_loader()
    communication.custom_ask.return_value = UploadChoice.ABORT.value
    first = UploadJob("project", Path("first.tif"), "url1", {})
    third = UploadJob("project", Path("third.tif"), "url2", {})
    task_manager = MagicMock()
    with (
        patch(
            "rana_qgis_plugin.loader.QFileDialog.getOpenFileNames",
            return_value=(["/tmp/first.tif", "/tmp/second.tif"], ""),
        ),
        patch(
            "rana_qgis_plugin.loader.prepare_new_file_upload",
            side_effect=[
                UploadPreparationResult(first),
                UploadPreparationResult(
                    None, "conflict", conflict_path="second.tif", exact_conflict=False
                ),
                UploadPreparationResult(third),
            ],
        ) as prepare,
        patch("rana_qgis_plugin.loader.FileUploadTask") as task_class,
        patch(
            "rana_qgis_plugin.loader.QgsApplication.taskManager",
            return_value=task_manager,
        ),
    ):
        loader.upload_files({"id": "project"}, "folder")
    communication.custom_ask.assert_called_once()
    assert prepare.call_count == 2
    task_manager.addTask.assert_not_called()
    task_class.assert_not_called()


def test_upload_files_collects_multiple_jobs_overwrite_all(no_commit_message_dialog):
    loader, communication = make_loader()
    communication.custom_ask.return_value = UploadChoice.OVERWRITE_ALL.value
    first = UploadJob("project", Path("first.tif"), "url1", {})
    second = UploadJob("project", Path("second.tif"), "url2", {})
    third = UploadJob("project", Path("third.tif"), "url3", {})
    task_manager = MagicMock()
    with (
        patch(
            "rana_qgis_plugin.loader.QFileDialog.getOpenFileNames",
            return_value=(["/tmp/first.tif", "/tmp/second.tif", "/tmp/third.tif"], ""),
        ),
        patch(
            "rana_qgis_plugin.loader.prepare_new_file_upload",
            side_effect=[
                UploadPreparationResult(first),
                UploadPreparationResult(
                    second, "conflict", conflict_path="second.tif", exact_conflict=False
                ),
                UploadPreparationResult(second),
                UploadPreparationResult(
                    third, "conflict", conflict_path="second.tif", exact_conflict=False
                ),
            ],
        ) as prepare,
        patch("rana_qgis_plugin.loader.FileUploadTask") as upload_task,
        patch(
            "rana_qgis_plugin.loader.QgsApplication.taskManager",
            return_value=task_manager,
        ),
    ):
        loader.upload_files({"id": "project"}, "folder")
    assert prepare.call_count == 4
    assert communication.custom_ask.call_count == 1
    task_manager.addTask.assert_called_once_with(upload_task.return_value)
    upload_task.assert_called_once_with([first, second, third])


# --- Layer 1: handle_upload_completed / handle_upload_file_started / handle_upload_file_failed ---


def test_handle_upload_completed_success_calls_callback():
    loader, communication = make_loader()
    callback = MagicMock()
    loader.handle_upload_completed(True, refresh_callback=callback)
    callback.assert_called_once_with()
    communication.bar_info.assert_called_once()


def test_handle_upload_completed_success_without_callback():
    loader, communication = make_loader()
    loader.handle_upload_completed(True)
    communication.bar_info.assert_called_once()


def test_handle_upload_completed_failure():
    loader, communication = make_loader()
    callback = MagicMock()
    loader.handle_upload_completed(False, refresh_callback=callback)
    communication.bar_error.assert_called_once()


def test_handle_upload_completed_cancelled():
    loader, communication = make_loader()
    task = MagicMock()
    task.isCanceled.return_value = True
    loader.handle_upload_completed(False, task)
    communication.bar_warn.assert_called_once()


def test_handle_upload_completed_clears_message_bar():
    loader, communication = make_loader()
    loader.handle_upload_completed(True)
    communication.clear_message_bar.assert_called_once()


def test_handle_upload_file_failed_logs_error():
    loader, communication = make_loader()
    loader.handle_upload_file_failed("/tmp/file.tif", "connection error")
    communication.log_err.assert_called_once()


def test_data_sync_acquires_and_releases_lock_and_clears_dirty_state():
    loader, communication = make_loader()
    task = MagicMock()
    task.rana_sync_keys = [("project", "descriptor")]
    task.failed_files = []
    task.isCanceled.return_value = False
    layer = MagicMock()

    with (
        patch.object(loader, "layers_for_keys", return_value=[layer]),
        patch("rana_qgis_plugin.loader.clear_dirty") as clear_dirty,
    ):
        assert loader.acquire_sync_keys(task.rana_sync_keys)
        loader.handle_sync_completed(
            task, DATA_SYNC_STATE_PROPERTY, "Data saved to Rana.", task.failed_files
        )

    clear_dirty.assert_not_called()
    layer.setCustomProperty.assert_called_once_with(
        DATA_SYNC_STATE_PROPERTY, LayerSyncState.CLEAN.value
    )
    assert not loader.layer_lock_registry.is_locked(("project", "descriptor"))
    communication.bar_info.assert_called_once()


def test_successful_raster_data_sync_captures_new_baseline(tmp_path, qgis_application):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    cache_dir = tmp_path / "cache"
    raster_path = cache_dir / "project" / "files" / "dem" / "dem.tif"
    create_test_raster(raster_path)
    layer = QgsRasterLayer(str(raster_path), "dem", "gdal")
    set_rana_refs(layer, RanaFileLayerRef("project", "dem.tif", "descriptor"))
    QgsProject.instance().addMapLayer(layer)
    with patch(
        "rana_qgis_plugin.layer_management.raster_dirty_evaluator.raster_source_path",
        return_value=raster_path,
    ):
        capture_raster_baseline(layer)
        original_baseline = layer.customProperty(DATA_FINGERPRINT_PROPERTY)
        raster_path.write_bytes(raster_path.read_bytes() + b"edited")
        layer.setCustomProperty(DATA_SYNC_STATE_PROPERTY, LayerSyncState.DIRTY.value)

        task = MagicMock()
        task.rana_sync_keys = [("project", "descriptor")]
        task.isCanceled.return_value = False
        with patch.object(loader, "layers_for_keys", return_value=[layer]):
            loader.handle_sync_completed(
                task, DATA_SYNC_STATE_PROPERTY, "Data saved to Rana.", []
            )

        assert layer.customProperty(DATA_FINGERPRINT_PROPERTY) != original_baseline
        assert (
            layer.customProperty(DATA_SYNC_STATE_PROPERTY) == LayerSyncState.CLEAN.value
        )
        assert evaluate_raster_data_dirty(layer) is LayerSyncState.CLEAN
    QgsProject.instance().clear()


def test_data_file_completed_updates_refs_for_matching_layers_only(qgis_application):
    project = QgsProject.instance()
    project.clear()
    loader, _ = make_loader()
    matching = []
    for name in ("roads", "roads table"):
        layer = QgsVectorLayer("Point?crs=EPSG:4326", name, "memory")
        set_rana_refs(
            layer,
            RanaFileLayerRef(
                "project", "roads.gpkg", "old-descriptor", file_ref="old-ref"
            ),
        )
        project.addMapLayer(layer)
        matching.append(layer)
    other = QgsVectorLayer("Point?crs=EPSG:4326", "other", "memory")
    set_rana_refs(other, RanaFileLayerRef("project", "other.gpkg", "other-desc"))
    project.addMapLayer(other)

    job = UploadJob("project", Path("roads.gpkg"), "url", {})
    job.sync_key = ("project", "roads.gpkg")
    job.file_ref = "new-ref"
    task = MagicMock()
    task.updated_descriptors = {"roads.gpkg": "new-descriptor"}
    loader.handle_data_file_completed(job, task, {})

    for layer in matching:
        ref = RanaFileLayerRef.from_layer(layer)
        assert ref is not None
        assert ref.file_ref == "new-ref"
        assert ref.descriptor_id == "new-descriptor"
    other_ref = RanaFileLayerRef.from_layer(other)
    assert other_ref is not None
    assert other_ref.file_ref is None
    assert other_ref.descriptor_id == "other-desc"

    unchanged_job = UploadJob("project", Path("roads.gpkg"), "url", {})
    unchanged_job.sync_key = ("project", "roads.gpkg")
    task.updated_descriptors = {"roads.gpkg": "latest-descriptor"}
    loader.handle_data_file_completed(unchanged_job, task, {})
    for layer in matching:
        ref = RanaFileLayerRef.from_layer(layer)
        assert ref is not None
        assert ref.file_ref == "new-ref"
        assert ref.descriptor_id == "latest-descriptor"


@pytest.mark.parametrize(
    "failures,cancelled",
    [(["upload failed"], False), ([], True)],
)
def test_failed_or_cancelled_raster_sync_keeps_dirty_state_and_baseline(
    tmp_path, qgis_application, failures, cancelled
):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    cache_dir = tmp_path / "cache"
    raster_path = cache_dir / "project" / "files" / "dem" / "dem.tif"
    create_test_raster(raster_path)
    layer = QgsRasterLayer(str(raster_path), "dem", "gdal")
    set_rana_refs(layer, RanaFileLayerRef("project", "dem.tif", "descriptor"))
    QgsProject.instance().addMapLayer(layer)
    with patch(
        "rana_qgis_plugin.layer_management.raster_dirty_evaluator.raster_source_path",
        return_value=raster_path,
    ):
        capture_raster_baseline(layer)
        baseline = layer.customProperty(DATA_FINGERPRINT_PROPERTY)
        raster_path.write_bytes(raster_path.read_bytes() + b"edited")
        layer.setCustomProperty(DATA_SYNC_STATE_PROPERTY, LayerSyncState.DIRTY.value)

        task = MagicMock()
        task.rana_sync_keys = [("project", "descriptor")]
        task.isCanceled.return_value = cancelled
        with patch.object(loader, "layers_for_keys", return_value=[layer]):
            loader.handle_sync_completed(
                task, DATA_SYNC_STATE_PROPERTY, "Data saved to Rana.", failures
            )

        assert layer.customProperty(DATA_FINGERPRINT_PROPERTY) == baseline
        assert (
            layer.customProperty(DATA_SYNC_STATE_PROPERTY) == LayerSyncState.DIRTY.value
        )
    QgsProject.instance().clear()


def test_data_sync_termination_releases_lock_without_clearing_dirty_state():
    loader, _ = make_loader()
    task = MagicMock()
    task.rana_sync_keys = [("project", "descriptor")]
    task.isCanceled.return_value = True
    assert loader.acquire_sync_keys(task.rana_sync_keys)

    with patch("rana_qgis_plugin.loader.clear_dirty") as clear_dirty:
        loader.release_sync_keys(task.rana_sync_keys)
        loader.handle_data_sync_terminated(task)

    clear_dirty.assert_not_called()
    assert not loader.layer_lock_registry.is_locked(("project", "descriptor"))


def test_style_sync_completion_clears_style_state_and_releases_lock():
    loader, communication = make_loader()
    task = MagicMock()
    task.rana_sync_keys = [("project", "descriptor")]
    task.failed_items = []
    task.isCanceled.return_value = False
    layer = MagicMock()

    with (
        patch.object(loader, "layers_for_keys", return_value=[layer]),
        patch("rana_qgis_plugin.loader.clear_dirty") as clear_dirty,
    ):
        assert loader.acquire_sync_keys(task.rana_sync_keys)
        loader.handle_sync_completed(
            task, "rana/style_dirty", "Styles saved to Rana.", task.failed_items
        )

    clear_dirty.assert_called_once_with(layer, "rana/style_dirty")
    assert not loader.layer_lock_registry.is_locked(("project", "descriptor"))
    communication.bar_info.assert_called_once()


def test_sync_key_acquisition_releases_partial_batch_on_conflict():
    loader, communication = make_loader()
    first = ("project", "first")
    second = ("project", "second")
    assert loader.layer_lock_registry.acquire(second)

    assert not loader.acquire_sync_keys([first, second])

    assert not loader.layer_lock_registry.is_locked(first)
    assert loader.layer_lock_registry.is_locked(second)
    communication.bar_warn.assert_not_called()


# --- Layer 2: full signal chain via real QgsTaskManager ---


def test_upload_files_full_chain_success(
    qgis_application, tmp_path, no_commit_message_dialog
):
    loader, communication = make_loader()
    job_path = tmp_path / "file.tif"
    job_path.write_bytes(b"data")
    callback = MagicMock()

    with (
        patch(
            "rana_qgis_plugin.loader.QFileDialog.getOpenFileNames",
            return_value=([str(job_path)], ""),
        ),
        patch(
            "rana_qgis_plugin.loader.prepare_new_file_upload",
            return_value=UploadPreparationResult(
                UploadJob(
                    "project",
                    job_path,
                    "http://upload.example.com",
                    {"path": "file.tif"},
                )
            ),
        ),
        patch("rana_qgis_plugin.workers.upload.requests.put") as mock_put,
        patch(
            "rana_qgis_plugin.workers.upload.finish_file_upload",
            return_value={"id": "file.tif", "descriptor_id": "desc"},
        ),
        patch(
            "rana_qgis_plugin.loader.QgsApplication.taskManager",
            return_value=QgsApplication.taskManager(),
        ),
    ):
        mock_put.return_value = MagicMock(raise_for_status=lambda: None)
        loader.upload_files({"id": "project"}, "folder", refresh_callback=callback)
        assert wait_for(lambda: communication.bar_info.called), "upload never completed"

    communication.progress_bar.assert_called_once_with(
        "Uploading file.tif", minimum=0, maximum=0
    )
    communication.bar_info.assert_called_once()
    communication.bar_error.assert_not_called()
    callback.assert_called_once_with()


def test_upload_files_full_chain_failure(
    qgis_application, tmp_path, no_commit_message_dialog
):
    loader, communication = make_loader()
    job_path = tmp_path / "file.tif"
    job_path.write_bytes(b"data")
    callback = MagicMock()

    with (
        patch(
            "rana_qgis_plugin.loader.QFileDialog.getOpenFileNames",
            return_value=([str(job_path)], ""),
        ),
        patch(
            "rana_qgis_plugin.loader.prepare_new_file_upload",
            return_value=UploadPreparationResult(
                UploadJob(
                    "project",
                    job_path,
                    "http://upload.example.com",
                    {"path": "file.tif"},
                )
            ),
        ),
        patch(
            "rana_qgis_plugin.workers.upload.requests.put",
            side_effect=OSError("network error"),
        ),
        patch(
            "rana_qgis_plugin.loader.QgsApplication.taskManager",
            return_value=QgsApplication.taskManager(),
        ),
    ):
        loader.upload_files({"id": "project"}, "folder", refresh_callback=callback)
        assert wait_for(lambda: communication.bar_error.called), (
            "failure never reported"
        )

    communication.progress_bar.assert_called_once_with(
        "Uploading file.tif", minimum=0, maximum=0
    )
    communication.bar_error.assert_called_once()
    communication.bar_info.assert_not_called()
    callback.assert_not_called()


class FakeTaskManager:
    def __init__(self):
        self.tasks = []

    def addTask(self, task):
        self.tasks.append(task)


@pytest.fixture
def task_manager(qgis_application):
    manager = FakeTaskManager()
    with (
        patch(
            "rana_qgis_plugin.loader.QgsApplication.taskManager",
            staticmethod(lambda: manager),
        ),
        patch("rana_qgis_plugin.loader.prepare_style_items", return_value=[]),
    ):
        yield manager


def make_style_item(file_id: str = "file.gpkg") -> StyleUploadItem:
    return StyleUploadItem(
        data_type=DataType.vector,
        local_file_path=file_id,
        file_ref_str=f"file {file_id}",
        upload_func=lambda files: None,
        project_id="project",
        descriptor_id="descriptor",
        file_id=file_id,
    )


def add_dirty_file_layer(file_id: str = "file.gpkg") -> QgsVectorLayer:
    layer = QgsVectorLayer("Point?crs=EPSG:4326", file_id, "memory")
    set_rana_refs(layer, RanaFileLayerRef("project", file_id, "descriptor"))
    layer.setCustomProperty(STYLE_DIRTY_PROPERTY, True)
    attach_style_dirty_tracking(layer)
    QgsProject.instance().addMapLayer(layer, False)
    return layer


def test_upload_styles_returns_started_task(task_manager):
    loader, _ = make_loader()
    loader.verify_style_target = lambda item, layers: True

    task = loader.upload_styles([make_style_item()])

    assert task is not None
    assert task_manager.tasks == [task]
    assert loader.layer_lock_registry.is_locked(("project", "file.gpkg"))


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
    task.style_watched_ids.update({changed.id(), unchanged.id()})
    task.style_changed_ids.add(changed.id())
    QgsProject.instance().addMapLayer(unchanged)

    Loader.clear_unchanged_style_dirty(task, [changed, unchanged])

    assert changed.customProperty("rana/style_dirty") is True
    assert not unchanged.customProperty("rana/style_dirty", False)

    # Removing the project-owned layer deletes it; clearing must skip it.
    QgsProject.instance().removeMapLayer(unchanged.id())
    Loader.clear_unchanged_style_dirty(task, [changed, unchanged])

    assert changed.customProperty("rana/style_dirty") is True


def test_upload_styles_keeps_layer_dirty_when_style_changes_during_sync(task_manager):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    layer = add_dirty_file_layer()
    loader.verify_style_target = lambda item, layers: True

    task = loader.upload_styles([make_style_item()])
    assert task is not None
    layer.styleChanged.emit()
    assert task.style_changed_ids == {layer.id()}

    task.taskCompleted.emit()

    assert is_style_dirty(layer)
    assert not loader.layer_lock_registry.is_locked(("project", "file.gpkg"))
    # Clear the recorded ID so a later signal can prove the completion handler
    # disconnected the watcher, rather than merely leaving the earlier ID set.
    task.style_changed_ids.clear()
    layer.styleChanged.emit()
    assert task.style_changed_ids == set()
    QgsProject.instance().clear()


def test_upload_styles_clears_dirty_layer_when_style_did_not_change(task_manager):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    layer = add_dirty_file_layer()
    loader.verify_style_target = lambda item, layers: True

    task = loader.upload_styles([make_style_item()])
    assert task is not None
    task.taskCompleted.emit()

    assert not is_style_dirty(layer)
    assert not loader.layer_lock_registry.is_locked(("project", "file.gpkg"))
    QgsProject.instance().clear()


def test_upload_styles_keeps_layer_opened_during_sync_dirty(task_manager):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    watched = add_dirty_file_layer()
    loader.verify_style_target = lambda item, layers: True

    task = loader.upload_styles([make_style_item()])
    assert task is not None
    opened_during_sync = add_dirty_file_layer()
    task.taskCompleted.emit()

    assert not is_style_dirty(watched)
    assert is_style_dirty(opened_during_sync)
    QgsProject.instance().clear()


def test_upload_styles_failure_keeps_dirty_state_and_disconnects_watcher(task_manager):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    layer = add_dirty_file_layer()
    loader.verify_style_target = lambda item, layers: True

    task = loader.upload_styles([make_style_item()])
    assert task is not None
    task.failed_items.append(("file.gpkg", "upload failed"))
    task.taskCompleted.emit()

    assert is_style_dirty(layer)
    assert not loader.layer_lock_registry.is_locked(("project", "file.gpkg"))
    # Failed completion must disconnect too; the dirty flag remains untouched.
    task.style_changed_ids.clear()
    layer.styleChanged.emit()
    assert task.style_changed_ids == set()
    QgsProject.instance().clear()


def test_upload_styles_termination_keeps_dirty_state_and_disconnects_watcher(
    task_manager,
):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    layer = add_dirty_file_layer()
    loader.verify_style_target = lambda item, layers: True

    task = loader.upload_styles([make_style_item()])
    assert task is not None
    task.taskTerminated.emit()

    assert is_style_dirty(layer)
    assert not loader.layer_lock_registry.is_locked(("project", "file.gpkg"))
    # Termination must disconnect the same watcher without clearing dirty state.
    task.style_changed_ids.clear()
    layer.styleChanged.emit()
    assert task.style_changed_ids == set()
    QgsProject.instance().clear()


def test_upload_styles_returns_none_when_sync_key_is_held(task_manager):
    loader, communication = make_loader()
    assert loader.layer_lock_registry.acquire(("project", "file.gpkg"))

    assert loader.upload_styles([make_style_item()]) is None

    assert task_manager.tasks == []
    communication.bar_warn.assert_called_once_with("A sync is already in progress.")


def test_upload_styles_returns_none_when_style_target_fails(task_manager):
    loader, _ = make_loader()
    loader.verify_style_target = lambda item, layers: False

    assert loader.upload_styles([make_style_item()]) is None

    assert task_manager.tasks == []
    assert not loader.layer_lock_registry.is_locked(("project", "file.gpkg"))


def test_upload_styles_refuses_a_file_layer_that_is_in_the_project_twice(
    task_manager, tmp_path
):
    gpkg = tmp_path / "file.gpkg"
    writer_layer = QgsVectorLayer("Point?crs=EPSG:4326", "pipes", "memory")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    options.layerName = "pipes"
    QgsVectorFileWriter.writeAsVectorFormatV3(
        writer_layer, str(gpkg), QgsCoordinateTransformContext(), options
    )
    layers = [
        QgsVectorLayer(f"{gpkg}|layername=pipes", name, "ogr")
        for name in ("pipes", "pipes copy")
    ]
    layer_source = capture_layer_styles(layers)
    item = replace(make_style_item(), layer_source=layer_source)
    loader, communication = make_loader()
    loader.verify_style_target = lambda item, layers: True

    assert loader.upload_styles([item]) is None

    assert task_manager.tasks == []
    communication.bar_warn.assert_called_once_with(
        "Layer 'pipes' of file file.gpkg is in the project more than once. "
        "Remove the extra copy before syncing its style."
    )
    assert not loader.layer_lock_registry.is_locked(("project", "file.gpkg"))
    assert not layer_source.qml_dir.exists()


def make_publication_style_item(
    publication_id: str, node_path: str, opened: int = 3
) -> tuple[StyleUploadItem, FakeLayerSource]:
    source = FakeLayerSource()
    item = StyleUploadItem(
        data_type=DataType.vector,
        local_file_path="file.gpkg",
        file_ref_str=f"publication {publication_id} {node_path}",
        upload_func=lambda files: "style-id",
        project_id="project",
        layer_source=source,
        publication=PublicationStyleTarget(publication_id, opened, node_path),
    )
    return item, source


def stub_publication_versions(latest_version: int):
    """Stub the version API: the latest version, or a base for a given version."""

    def details(publication_id, version=None, latest=True):
        if latest:
            return {
                "version": latest_version,
                "created_at": "2026-12-14T10:00:00Z",
                "creator": {"given_name": "Jane", "family_name": "Doe"},
            }
        return {"version": version, "maps": []}

    return patch("rana_qgis_plugin.loader.get_publication_version_details", details)


def test_sync_publication_styles_starts_one_task_per_publication(task_manager):
    loader, _ = make_loader()
    first, _ = make_publication_style_item("pub-1", "0:a")
    second, _ = make_publication_style_item("pub-1", "0:b")
    other, _ = make_publication_style_item("pub-2", "0:c")

    with stub_publication_versions(3):
        loader.sync_publication_styles([first, second, other])

    assert len(task_manager.tasks) == 2
    context = task_manager.tasks[0].publication_sync
    assert context.publication_id == "pub-1"
    assert context.opened_version == 3
    assert context.target_version == 4
    assert context.node_paths == ["0:a", "0:b"]
    assert loader.layer_lock_registry.is_locked(("project", "pub-1"))
    assert loader.layer_lock_registry.is_locked(("project", "pub-2"))


def test_sync_publication_styles_is_refused_while_sync_in_progress(task_manager):
    loader, communication = make_loader()
    assert loader.layer_lock_registry.acquire(("project", "pub-1"))
    item, source = make_publication_style_item("pub-1", "0:a")

    with stub_publication_versions(3):
        loader.sync_publication_styles([item])

    assert task_manager.tasks == []
    communication.bar_warn.assert_called_once_with("A sync is already in progress.")
    assert source.discarded


def test_publication_overwrite_targets_one_above_latest(task_manager):
    loader, communication = make_loader()
    communication.custom_ask.return_value = "Overwrite"
    item, _ = make_publication_style_item("pub-1", "0:a", opened=3)

    with stub_publication_versions(5):
        loader.sync_publication_styles([item])

    assert task_manager.tasks[0].publication_sync.target_version == 6
    prompt = communication.custom_ask.call_args.args[2]
    assert "newer version (by Jane Doe" in prompt


def test_publication_conflict_cancel_releases_key_and_other_publications_continue(
    task_manager,
):
    loader, communication = make_loader()
    communication.custom_ask.return_value = "Cancel"
    conflicting, conflicting_source = make_publication_style_item(
        "pub-1", "0:a", opened=3
    )
    current, _ = make_publication_style_item("pub-2", "0:b", opened=5)

    def details(publication_id, version=None, latest=True):
        newest = 4 if publication_id == "pub-1" else 5
        return {"version": newest if latest else version, "maps": []}

    with patch("rana_qgis_plugin.loader.get_publication_version_details", details):
        loader.sync_publication_styles([conflicting, current])

    assert [t.publication_sync.publication_id for t in task_manager.tasks] == ["pub-2"]
    assert not loader.layer_lock_registry.is_locked(("project", "pub-1"))
    assert loader.layer_lock_registry.is_locked(("project", "pub-2"))
    assert conflicting_source.discarded


def make_publication_sync_task(node_paths, results, failed=()):
    base = {
        "version": 3,
        "maps": [
            {
                "name": "Map",
                "layers": [
                    {"name": "foo", "type": "layer"},
                    {"name": "bar", "type": "layer"},
                ],
            }
        ],
    }
    task = StyleUploadTask([])
    task.publication_sync = PublicationSyncContext(
        project_id="project",
        publication_id="pub-1",
        opened_version=3,
        target_version=4,
        base=base,
        node_paths=node_paths,
    )
    task.results = results
    task.failed_items = list(failed)
    task.rana_sync_keys = [("project", "pub-1")]
    # Mirrors start_publication_style_sync, which watches these layers at start.
    task.style_watched_ids = {
        layer.id()
        for layer in Loader.publication_layers_for("project", "pub-1", node_paths)
    }
    return task


def add_dirty_publication_layer(node_path: str) -> QgsVectorLayer:
    layer = QgsVectorLayer("Point?crs=EPSG:4326", node_path, "memory")
    set_rana_refs(
        layer,
        RanaPublicationLayerRef(
            project_id="project",
            publication_id="pub-1",
            file_id=f"file-{node_path}",
            node_path=node_path,
        ),
    )
    layer.setCustomProperty(STYLE_DIRTY_PROPERTY, True)
    attach_style_dirty_tracking(layer)
    QgsProject.instance().addMapLayer(layer, False)
    return layer


def test_publication_style_change_during_sync_stays_dirty_and_watcher_stops(
    task_manager, qgis_application
):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    foo = add_dirty_publication_layer("0:Map/0:foo")
    bar = add_dirty_publication_layer("0:Map/1:bar")
    item, _ = make_publication_style_item("pub-1", "0:Map/0:foo")

    with stub_publication_versions(3):
        task = loader.start_publication_style_sync("project", "pub-1", [item])
    assert task is not None
    task.results = {0: "style-foo"}
    foo.styleChanged.emit()
    bar.styleChanged.emit()
    assert task.style_changed_ids == {foo.id()}

    with patch("rana_qgis_plugin.loader.upload_publication_version"):
        task.taskCompleted.emit()

    assert is_style_dirty(foo)
    assert is_style_dirty(bar)
    assert not loader.layer_lock_registry.is_locked(("project", "pub-1"))
    task.style_changed_ids.clear()
    foo.styleChanged.emit()
    assert task.style_changed_ids == set()
    QgsProject.instance().clear()


def test_publication_style_failure_keeps_dirty_and_disconnects_watcher(
    task_manager, qgis_application
):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    foo = add_dirty_publication_layer("0:Map/0:foo")
    item, _ = make_publication_style_item("pub-1", "0:Map/0:foo")

    with stub_publication_versions(3):
        task = loader.start_publication_style_sync("project", "pub-1", [item])
    assert task is not None
    task.failed_items.append(("foo", "upload failed"))
    task.taskCompleted.emit()

    assert is_style_dirty(foo)
    assert not loader.layer_lock_registry.is_locked(("project", "pub-1"))
    task.style_changed_ids.clear()
    foo.styleChanged.emit()
    assert task.style_changed_ids == set()
    QgsProject.instance().clear()


def test_publication_style_termination_keeps_dirty_and_disconnects_watcher(
    task_manager, qgis_application
):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    foo = add_dirty_publication_layer("0:Map/0:foo")
    item, _ = make_publication_style_item("pub-1", "0:Map/0:foo")

    with stub_publication_versions(3):
        task = loader.start_publication_style_sync("project", "pub-1", [item])
    assert task is not None
    task.taskTerminated.emit()

    assert is_style_dirty(foo)
    assert not loader.layer_lock_registry.is_locked(("project", "pub-1"))
    task.style_changed_ids.clear()
    foo.styleChanged.emit()
    assert task.style_changed_ids == set()
    QgsProject.instance().clear()


def test_publication_sync_posts_version_and_clears_only_synced_layers(qgis_application):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    foo = add_dirty_publication_layer("0:Map/0:foo")
    bar = add_dirty_publication_layer("0:Map/1:bar")
    task = make_publication_sync_task(["0:Map/0:foo"], {0: "style-foo"})
    assert loader.layer_lock_registry.acquire(("project", "pub-1"))

    with patch("rana_qgis_plugin.loader.upload_publication_version") as post:
        loader.handle_publication_sync_completed(task)

    payload = post.call_args.args[1]
    assert payload["version"] == 4
    assert payload["maps"][0]["layers"][0]["properties"]["style_id"] == "style-foo"
    assert "properties" not in payload["maps"][0]["layers"][1]
    assert not is_style_dirty(foo)
    assert is_style_dirty(bar)
    assert opened_publication_version(foo) == 4
    assert not loader.layer_lock_registry.is_locked(("project", "pub-1"))
    QgsProject.instance().clear()


def test_publication_sync_emits_version_synced_for_browser_items(qgis_application):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    add_dirty_publication_layer("0:Map/0:foo")
    task = make_publication_sync_task(["0:Map/0:foo"], {0: "style-foo"})
    assert loader.layer_lock_registry.acquire(("project", "pub-1"))
    received = []
    loader.publication_version_synced.connect(lambda *args: received.append(args))

    with patch("rana_qgis_plugin.loader.upload_publication_version"):
        loader.handle_publication_sync_completed(task)

    assert received == [("pub-1", 3, 4, {"0:Map/0:foo": "style-foo"})]
    QgsProject.instance().clear()


def test_publication_sync_with_failed_style_posts_nothing(qgis_application):
    QgsProject.instance().clear()
    loader, communication = make_loader()
    foo = add_dirty_publication_layer("0:Map/0:foo")
    task = make_publication_sync_task(["0:Map/0:foo"], {}, failed=[("foo", "broke")])
    assert loader.layer_lock_registry.acquire(("project", "pub-1"))

    with patch("rana_qgis_plugin.loader.upload_publication_version") as post:
        loader.handle_publication_sync_completed(task)

    post.assert_not_called()
    assert is_style_dirty(foo)
    communication.bar_error.assert_called_once()
    assert not loader.layer_lock_registry.is_locked(("project", "pub-1"))
    QgsProject.instance().clear()


def test_publication_sync_conflict_overwrite_posts_one_above_latest(qgis_application):
    QgsProject.instance().clear()
    loader, communication = make_loader()
    communication.custom_ask.return_value = "Overwrite"
    foo = add_dirty_publication_layer("0:Map/0:foo")
    task = make_publication_sync_task(["0:Map/0:foo"], {0: "style-foo"})
    conflict = ConflictError("Conflict", {"version": 6, "created_by_name": "Jane"})

    with (
        patch(
            "rana_qgis_plugin.loader.upload_publication_version",
            side_effect=[conflict, {}],
        ) as post,
        patch(
            "rana_qgis_plugin.loader.get_publication_version_details",
            return_value={"version": 6},
        ),
    ):
        loader.handle_publication_sync_completed(task)

    assert [call.args[1]["version"] for call in post.call_args_list] == [4, 7]
    assert not is_style_dirty(foo)
    assert opened_publication_version(foo) == 7
    QgsProject.instance().clear()


def test_publication_sync_conflict_cancel_posts_once_and_keeps_layers_dirty(
    qgis_application,
):
    QgsProject.instance().clear()
    loader, communication = make_loader()
    communication.custom_ask.return_value = "Cancel"
    foo = add_dirty_publication_layer("0:Map/0:foo")
    task = make_publication_sync_task(["0:Map/0:foo"], {0: "style-foo"})
    conflict = ConflictError("Conflict", {"version": 6})

    with patch(
        "rana_qgis_plugin.loader.upload_publication_version", side_effect=conflict
    ) as post:
        loader.handle_publication_sync_completed(task)

    assert post.call_count == 1
    assert is_style_dirty(foo)
    assert opened_publication_version(foo) is None
    QgsProject.instance().clear()


def test_publication_sync_second_conflict_reports_changed_again(qgis_application):
    QgsProject.instance().clear()
    loader, communication = make_loader()
    communication.custom_ask.return_value = "Overwrite"
    foo = add_dirty_publication_layer("0:Map/0:foo")
    task = make_publication_sync_task(["0:Map/0:foo"], {0: "style-foo"})
    conflict = ConflictError("Conflict", {"version": 6})

    with (
        patch(
            "rana_qgis_plugin.loader.upload_publication_version",
            side_effect=[conflict, conflict],
        ) as post,
        patch(
            "rana_qgis_plugin.loader.get_publication_version_details",
            return_value={"version": 6},
        ),
    ):
        loader.handle_publication_sync_completed(task)

    assert [call.args[1]["version"] for call in post.call_args_list] == [4, 7]
    assert is_style_dirty(foo)
    assert opened_publication_version(foo) is None
    communication.bar_error.assert_called_once()
    assert "changed again" in communication.bar_error.call_args.args[0]
    communication.log_err.assert_called_once()
    assert not loader.layer_lock_registry.is_locked(("project", "pub-1"))
    QgsProject.instance().clear()


def test_publication_sync_ignores_layers_of_other_project(qgis_application):
    QgsProject.instance().clear()
    loader, _ = make_loader()
    own = add_dirty_publication_layer("0:Map/0:foo")
    other = add_dirty_publication_layer("0:Map/0:foo")
    set_rana_refs(
        other,
        RanaPublicationLayerRef(
            project_id="other-project",
            publication_id="pub-1",
            file_id="file-0:Map/0:foo",
            node_path="0:Map/0:foo",
        ),
    )
    task = make_publication_sync_task(["0:Map/0:foo"], {0: "style-foo"})
    assert loader.layer_lock_registry.acquire(("project", "pub-1"))

    with patch("rana_qgis_plugin.loader.upload_publication_version"):
        loader.handle_publication_sync_completed(task)

    assert not is_style_dirty(own)
    assert is_style_dirty(other)
    QgsProject.instance().clear()


def test_publication_style_failure_terminated_reports_publication_message(
    qgis_application,
):
    loader, communication = make_loader()
    task = make_publication_sync_task(["0:Map/0:foo"], {}, failed=[("foo", "broke")])

    with patch.object(task, "isCanceled", return_value=False):
        loader.handle_style_sync_terminated(task)

    communication.bar_error.assert_called_once_with(
        "Not all styles could be uploaded; no new publication version was created."
    )


def test_publication_style_cancel_terminated_keeps_cancel_message(qgis_application):
    loader, communication = make_loader()
    task = make_publication_sync_task(["0:Map/0:foo"], {})

    with patch.object(task, "isCanceled", return_value=True):
        loader.handle_style_sync_terminated(task)

    communication.bar_warn.assert_called_once_with("Style upload cancelled.")
    communication.bar_error.assert_not_called()
