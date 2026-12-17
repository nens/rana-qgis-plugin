from contextlib import contextmanager
from typing import cast

from qgis.core import QgsProject, QgsVectorLayer

from rana_qgis_plugin.layer_management import close_sync_prompt
from rana_qgis_plugin.layer_management.close_sync_prompt import (
    CONTINUE_WITHOUT_SYNCING,
    SYNC_NOW,
    LayerRemovalSyncPrompt,
    ProjectCloseSyncPrompt,
)
from rana_qgis_plugin.layer_management.layer_tree_menu import LayerTreeMenuProvider
from rana_qgis_plugin.layer_management.sync_summary import build_summary
from tests.layer_management.sync_prompt_helpers import (
    ChoiceRecorder,
    SyncRecorder,
    add_file_group,
    add_publication_group,
    dispatched_node_paths,
    make_linked_layer,
    shown_paths,
)


@contextmanager
def make_project_close_prompt(project, choice):
    with ChoiceRecorder(close_sync_prompt, choice) as communication:
        sync = SyncRecorder()
        prompt = ProjectCloseSyncPrompt(project, cast(LayerTreeMenuProvider, sync))
        yield prompt, communication, sync


def test_project_clear_skips_prompt_when_there_are_no_dirty_layers(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    with make_project_close_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()

        try:
            project.clear()
            assert communication.shown == []
            assert sync.style_groups == []
            assert sync.data_groups == []
        finally:
            prompt.disconnect()


def test_continue_without_syncing_does_not_dispatch_uploads(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "dirty", "memory"), "dirty.gpkg"
    )
    layer.setCustomProperty("rana/style_dirty", True)
    add_file_group(root, "dirty-file", layer)
    with make_project_close_prompt(project, CONTINUE_WITHOUT_SYNCING) as (
        prompt,
        communication,
        sync,
    ):
        prompt.connect()

        try:
            project.clear()
            assert len(communication.shown) == 1
            changes = communication.shown[0]
            assert build_summary(changes) == "1 file has unsynced changes (style)."
            assert shown_paths(changes) == {"dirty.gpkg"}
            assert sync.style_groups == []
            assert sync.data_groups == []
        finally:
            prompt.disconnect()


def test_continue_without_syncing_releases_captured_style_snapshots(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "dirty", "memory"), "dirty.gpkg"
    )
    layer.setCustomProperty("rana/style_dirty", True)
    add_file_group(root, "dirty-file", layer)
    with make_project_close_prompt(project, CONTINUE_WITHOUT_SYNCING) as (
        prompt,
        communication,
        sync,
    ):
        prompt.connect()

        try:
            project.clear()
            assert sync.captured_style_items
            assert all(
                item.layer_source.discarded for item in sync.captured_style_items
            )
        finally:
            prompt.disconnect()


def test_sync_now_keeps_captured_style_snapshots_for_the_upload(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "dirty", "memory"), "dirty.gpkg"
    )
    layer.setCustomProperty("rana/style_dirty", True)
    add_file_group(root, "dirty-file", layer)
    with make_project_close_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()

        try:
            project.clear()
            assert sync.captured_style_items
            assert not any(
                item.layer_source.discarded for item in sync.captured_style_items
            )
        finally:
            prompt.disconnect()


def test_project_clear_snapshots_styles_before_prompting(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "dirty", "memory"), "dirty.gpkg"
    )
    layer.setCustomProperty("rana/style_dirty", True)
    add_file_group(root, "dirty-file", layer)
    with make_project_close_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()

        try:
            project.clear()
            # The upload task runs after the project is gone, so the close path
            # must never hand over live layer references.
            assert sync.capture_for_close == [True]
        finally:
            prompt.disconnect()


def test_sync_now_routes_each_dirty_group_to_its_own_sync_type(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    style_layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "style", "memory"), "style.gpkg"
    )
    data_layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "data", "memory"), "data.gpkg"
    )
    style_layer.setCustomProperty("rana/style_dirty", True)
    data_layer.setCustomProperty("rana/data_sync_state", "dirty")
    add_file_group(root, "style-file", style_layer)
    add_file_group(root, "data-file", data_layer)
    with make_project_close_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()

        try:
            project.clear()
            assert sync.style_groups == ["style.gpkg"]
            assert sync.data_groups == ["data.gpkg"]
        finally:
            prompt.disconnect()


def test_prompt_reports_change_kinds_separately_on_project_clear(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    style_layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "style", "memory"), "style.gpkg"
    )
    data_layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "data", "memory"), "data.gpkg"
    )
    style_layer.setCustomProperty("rana/style_dirty", True)
    data_layer.setCustomProperty("rana/data_sync_state", "dirty")
    add_file_group(root, "style-file", style_layer)
    add_file_group(root, "data-file", data_layer)
    with make_project_close_prompt(project, CONTINUE_WITHOUT_SYNCING) as (
        prompt,
        communication,
        sync,
    ):
        prompt.connect()

        try:
            project.clear()
            changes = communication.shown[0]
            assert build_summary(changes) == (
                "2 files have unsynced changes (data: 1, style: 1)."
            )
            assert changes.data and changes.style
        finally:
            prompt.disconnect()


def test_prompt_says_style_only_when_just_the_style_is_dirty(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "style", "memory"), "style.gpkg"
    )
    layer.setCustomProperty("rana/style_dirty", True)
    add_file_group(root, "style-file", layer)
    with make_project_close_prompt(project, CONTINUE_WITHOUT_SYNCING) as (
        prompt,
        communication,
        sync,
    ):
        prompt.connect()

        try:
            project.clear()
            changes = communication.shown[0]
            assert build_summary(changes) == "1 file has unsynced changes (style)."
            assert not changes.data
        finally:
            prompt.disconnect()


def test_is_clearing_flag_is_set_during_the_prompt_and_reset_after_clear(
    qgis_application,
):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "dirty", "memory"), "dirty.gpkg"
    )
    layer.setCustomProperty("rana/style_dirty", True)
    add_file_group(root, "dirty-file", layer)
    with make_project_close_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        removal = LayerRemovalSyncPrompt(
            project, cast(LayerTreeMenuProvider, sync), prompt
        )
        prompt.connect()
        removal.connect()

        try:
            assert prompt.is_clearing is False
            project.clear()
            assert len(communication.shown) == 1
            assert prompt.is_clearing is False
        finally:
            removal.disconnect()
            prompt.disconnect()


def test_unchecked_files_are_not_dispatched_and_their_snapshots_are_released(
    qgis_application,
):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    kept = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "kept", "memory"), "kept.gpkg"
    )
    skipped = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "skipped", "memory"), "skipped.gpkg"
    )
    kept.setCustomProperty("rana/style_dirty", True)
    skipped.setCustomProperty("rana/style_dirty", True)
    add_file_group(root, "kept-file", kept)
    add_file_group(root, "skipped-file", skipped)
    with ChoiceRecorder(
        close_sync_prompt, SYNC_NOW, unchecked=frozenset({"skipped.gpkg"})
    ) as communication:
        sync = SyncRecorder()
        prompt = ProjectCloseSyncPrompt(project, cast(LayerTreeMenuProvider, sync))
        prompt.connect()

        try:
            project.clear()
            assert sync.style_groups == ["kept.gpkg"]
            discarded = {
                item.file_ref_str: item.layer_source.discarded
                for item in sync.captured_style_items
            }
            assert discarded == {
                "file kept.gpkg": False,
                "file skipped.gpkg": True,
            }
        finally:
            prompt.disconnect()


def test_closing_project_prompts_for_dirty_publication_layers(qgis_application):
    project = QgsProject()
    add_publication_group(project, ["first", "second"])
    with make_project_close_prompt(project, SYNC_NOW) as (
        project_close,
        communication,
        sync,
    ):
        project_close.connect()
        try:
            project.clear()
        finally:
            project_close.disconnect()

    assert len(communication.shown) == 1
    assert dispatched_node_paths(sync) == ["0:first", "1:second"]


def test_closing_project_shows_one_dialog_for_file_and_publication_styles(
    qgis_application,
):
    project = QgsProject()
    add_publication_group(project, ["publication-layer"])
    file_layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "file", "memory"), "file.gpkg"
    )
    file_layer.setCustomProperty("rana/style_dirty", True)
    add_file_group(project.layerTreeRoot(), "file-group", file_layer)
    with make_project_close_prompt(project, SYNC_NOW) as (
        project_close,
        communication,
        sync,
    ):
        project_close.connect()
        try:
            project.clear()
        finally:
            project_close.disconnect()

    assert len(communication.shown) == 1
    assert len(sync.dispatched_style_items) == 2
    assert sync.style_groups[0] == "file.gpkg"


def test_clean_publication_layers_do_not_prompt_on_close(qgis_application):
    project = QgsProject()
    _, layers = add_publication_group(project, ["layer"])
    layers[0].setCustomProperty("rana/style_dirty", False)
    with make_project_close_prompt(project, SYNC_NOW) as (
        project_close,
        communication,
        _sync,
    ):
        project_close.connect()
        try:
            project.clear()
        finally:
            project_close.disconnect()

    assert communication.shown == []
