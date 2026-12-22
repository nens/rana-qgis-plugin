from contextlib import contextmanager
from typing import cast

from qgis.core import QgsLayerTreeGroup, QgsProject, QgsVectorLayer

from rana_qgis_plugin.layer_management import close_sync_prompt
from rana_qgis_plugin.layer_management.close_sync_prompt import (
    CONTINUE_WITHOUT_SYNCING,
    SYNC_NOW,
    LayerRemovalSyncPrompt,
    ProjectCloseSyncPrompt,
)
from rana_qgis_plugin.layer_management.layer_dirty_flags import STYLE_DIRTY_PROPERTY
from rana_qgis_plugin.layer_management.layer_manager import GROUP_FILE_ID_KEY
from rana_qgis_plugin.layer_management.layer_sync_state import has_unsynced_style
from rana_qgis_plugin.layer_management.layer_tree_menu import LayerTreeMenuProvider
from rana_qgis_plugin.layer_management.sync_lock import sync_key
from rana_qgis_plugin.workers.styling import StyleUploadTask
from tests.layer_management.sync_prompt_helpers import (
    ChoiceRecorder,
    SyncRecorder,
    add_file_group,
    add_publication_group,
    dispatched_node_paths,
    make_linked_layer,
)
from tests.layer_management.test_layer_tree_menu import add_file_layer, build_provider
from tests.loader.helpers import make_loader


@contextmanager
def make_layer_removal_prompt(project, choice):
    """Build a disconnected `ProjectCloseSyncPrompt` (never True here) plus
    the `LayerRemovalSyncPrompt` under test, matching how they're wired in
    production (the removal prompt always needs a project-close companion to
    check `is_clearing`, even when this test never triggers a project clear).
    """
    with ChoiceRecorder(close_sync_prompt, choice) as communication:
        sync = SyncRecorder()
        project_close = ProjectCloseSyncPrompt(
            project, cast(LayerTreeMenuProvider, sync)
        )
        prompt = LayerRemovalSyncPrompt(
            project, cast(LayerTreeMenuProvider, sync), project_close
        )
        yield prompt, communication, sync


def test_removing_dirty_project_layer_prompts_and_dispatches_sync(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    group = root.addGroup("dirty-file")
    assert group is not None
    layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "dirty", "memory"), "dirty.gpkg"
    )
    project.addMapLayer(layer, False)
    group.addLayer(layer)
    layer.setCustomProperty("rana/data_sync_state", "dirty")
    with make_layer_removal_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()

        try:
            project.removeMapLayer(layer.id())
            # Removal reaches the layer tree before the registry signal, so the
            # prompt is batched via a zero-delay timer.
            qgis_application.processEvents()
            assert sync.data_groups == ["dirty.gpkg"]
            assert sync.style_groups == []
        finally:
            prompt.disconnect()


def test_removing_group_with_multiple_dirty_layers_prompts_once(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    group = root.addGroup("multi-layer-file")
    assert group is not None
    first = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "first", "memory"), "multi.gpkg"
    )
    second = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "second", "memory"), "multi.gpkg"
    )
    project.addMapLayer(first, False)
    project.addMapLayer(second, False)
    group.addLayer(first)
    group.addLayer(second)
    first.setCustomProperty("rana/data_sync_state", "dirty")
    second.setCustomProperty("rana/style_dirty", True)
    with make_layer_removal_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()

        root.removeChildNode(group)
        # Tree-driven group removal batches the prompt via a zero-delay timer.
        qgis_application.processEvents()

        assert len(communication.shown) == 1
        assert sync.data_groups == ["multi.gpkg"]
        assert sync.style_groups == ["multi.gpkg"]
        prompt.disconnect()


def test_tree_removal_clears_prompted_ids_for_removed_sibling_only(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    layers = []
    groups = []
    for name in ("first", "middle", "last"):
        layer = make_linked_layer(
            QgsVectorLayer("Point?crs=EPSG:4326", name, "memory"), f"{name}.gpkg"
        )
        layer.setCustomProperty("rana/data_sync_state", "dirty")
        project.addMapLayer(layer, False)
        groups.append(add_file_group(root, f"{name}-file", layer))
        layers.append(layer)

    with make_layer_removal_prompt(project, CONTINUE_WITHOUT_SYNCING) as (prompt, _, _):
        prompt.connect()
        first_id, middle_id, last_id = (layer.id() for layer in layers)
        prompt._prompted_layer_ids.update({first_id, middle_id, last_id})

        root.removeChildNode(groups[1])
        qgis_application.processEvents()

        assert prompt._prompted_layer_ids == set()
        prompt.disconnect()


def test_disconnect_cancels_pending_prompt_and_discards_style_snapshot(
    qgis_application,
):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "dirty", "memory"), "dirty.gpkg"
    )
    layer.setCustomProperty("rana/style_dirty", True)
    group = add_file_group(root, "dirty-file", layer)
    with make_layer_removal_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()

        root.removeChildNode(group)
        assert prompt._flush_timer.isActive()
        assert sync.captured_style_items

        prompt.disconnect()
        qgis_application.processEvents()

        assert communication.shown == []
        assert all(item.layer_source.discarded for item in sync.captured_style_items)


def test_removing_parent_group_with_multiple_dirty_file_groups_prompts_once(
    qgis_application,
):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    parent_group = root.addGroup("parent")
    assert parent_group is not None

    first = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "first", "memory"), "first.gpkg"
    )
    second = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "second", "memory"), "second.gpkg"
    )
    project.addMapLayer(first, False)
    project.addMapLayer(second, False)
    add_file_group(parent_group, "first-file", first)
    add_file_group(parent_group, "second-file", second)
    first.setCustomProperty("rana/data_sync_state", "dirty")
    second.setCustomProperty("rana/style_dirty", True)
    with make_layer_removal_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()

        try:
            root.removeChildNode(parent_group)
            # Tree-driven group removal batches the prompt via a zero-delay timer.
            qgis_application.processEvents()

            assert len(communication.shown) == 1
            assert sync.data_groups == ["first.gpkg"]
            assert sync.style_groups == ["second.gpkg"]
        finally:
            prompt.disconnect()


def test_removal_prompt_is_suppressed_while_project_is_clearing(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "dirty", "memory"), "dirty.gpkg"
    )
    project.addMapLayer(layer, False)
    group = root.addGroup("dirty-file")
    assert group is not None
    group.addLayer(layer)
    layer.setCustomProperty("rana/data_sync_state", "dirty")

    with ChoiceRecorder(close_sync_prompt, CONTINUE_WITHOUT_SYNCING) as communication:
        sync = SyncRecorder()
        project_close = ProjectCloseSyncPrompt(
            project, cast(LayerTreeMenuProvider, sync)
        )
        removal = LayerRemovalSyncPrompt(
            project, cast(LayerTreeMenuProvider, sync), project_close
        )
        project_close.is_clearing = True
        removal.connect()

        try:
            project.removeMapLayer(layer.id())
            qgis_application.processEvents()
            assert communication.shown == []
            assert sync.data_groups == []
            assert sync.style_groups == []
        finally:
            removal.disconnect()


def test_moving_dirty_layer_node_within_file_group_does_not_prompt(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "dirty", "memory"), "dirty.gpkg"
    )
    layer.setCustomProperty("rana/data_sync_state", "dirty")
    project.addMapLayer(layer, False)
    group = add_file_group(root, "dirty-file", layer)
    with make_layer_removal_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()
        try:
            node = group.findLayer(layer.id())
            # Same as QgsLayerTreeModel drop: insert a clone, then remove the original.
            group.insertChildNode(0, node.clone())
            group.removeChildNode(node)
            qgis_application.processEvents()

            assert communication.shown == []
            assert sync.data_groups == []
            assert layer.id() not in prompt._prompted_layer_ids
        finally:
            prompt.disconnect()


def test_real_removal_after_layer_node_move_still_prompts(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    layer = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "dirty", "memory"), "dirty.gpkg"
    )
    layer.setCustomProperty("rana/data_sync_state", "dirty")
    project.addMapLayer(layer, False)
    group = add_file_group(root, "dirty-file", layer)
    with make_layer_removal_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()
        try:
            node = group.findLayer(layer.id())
            group.insertChildNode(0, node.clone())
            group.removeChildNode(node)
            qgis_application.processEvents()
            assert communication.shown == []

            project.removeMapLayer(layer.id())
            qgis_application.processEvents()

            assert len(communication.shown) == 1
            assert sync.data_groups == ["dirty.gpkg"]
        finally:
            prompt.disconnect()


def test_removing_dirty_publication_layer_prompts_once_without_file_groups(
    qgis_application,
):
    project = QgsProject()
    _, layers = add_publication_group(project, ["first", "second"])
    with make_layer_removal_prompt(project, SYNC_NOW) as (removal, communication, sync):
        removal.connect()
        try:
            project.removeMapLayer(layers[0].id())
            qgis_application.processEvents()
        finally:
            removal.disconnect()

    assert len(communication.shown) == 1
    # The dirty sibling stays in the project and is not part of the prompt.
    assert dispatched_node_paths(sync) == ["0:first"]
    assert sync.data_groups == []


def test_removing_publication_group_prompts_once_for_all_dirty_layers(
    qgis_application,
):
    project = QgsProject()
    group, _ = add_publication_group(project, ["first", "second"])
    with make_layer_removal_prompt(project, SYNC_NOW) as (removal, communication, sync):
        removal.connect()
        try:
            project.layerTreeRoot().removeChildNode(group)
            qgis_application.processEvents()
        finally:
            removal.disconnect()

    assert len(communication.shown) == 1
    assert dispatched_node_paths(sync) == ["0:first", "1:second"]


def test_sibling_still_in_tree_prompts_again_when_removed_later(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    group = root.addGroup("dirty-file")
    assert group is not None
    first = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "first", "memory"), "dirty.gpkg"
    )
    second = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "second", "memory"), "dirty.gpkg"
    )
    project.addMapLayer(first, False)
    project.addMapLayer(second, False)
    group.addLayer(first)
    group.addLayer(second)
    first.setCustomProperty("rana/data_sync_state", "dirty")
    second.setCustomProperty("rana/data_sync_state", "dirty")
    with make_layer_removal_prompt(project, CONTINUE_WITHOUT_SYNCING) as (
        prompt,
        communication,
        _sync,
    ):
        prompt.connect()
        try:
            project.removeMapLayer(first.id())
            qgis_application.processEvents()
            assert len(communication.shown) == 1

            project.removeMapLayer(second.id())
            qgis_application.processEvents()
            assert len(communication.shown) == 2
        finally:
            prompt.disconnect()


def test_same_file_layer_in_other_group_prompts_again_when_removed_later(
    qgis_application,
):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    first_group = root.addGroup("first-group")
    second_group = root.addGroup("second-group")
    first = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "first", "memory"), "dirty.gpkg"
    )
    second = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "second", "memory"), "dirty.gpkg"
    )
    project.addMapLayer(first, False)
    project.addMapLayer(second, False)
    first_group.addLayer(first)
    second_group.addLayer(second)
    first.setCustomProperty("rana/data_sync_state", "dirty")
    second.setCustomProperty("rana/data_sync_state", "dirty")
    with make_layer_removal_prompt(project, CONTINUE_WITHOUT_SYNCING) as (
        prompt,
        communication,
        _sync,
    ):
        prompt.connect()
        try:
            project.removeMapLayer(first.id())
            qgis_application.processEvents()
            assert len(communication.shown) == 1

            project.removeMapLayer(second.id())
            qgis_application.processEvents()
            assert len(communication.shown) == 2
        finally:
            prompt.disconnect()


def test_immediate_prompt_while_layer_node_still_attached_prompts_once(
    qgis_application,
):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    group = root.addGroup("dirty-file")
    assert group is not None
    first = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "first", "memory"), "dirty.gpkg"
    )
    second = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "second", "memory"), "dirty.gpkg"
    )
    project.addMapLayer(first, False)
    project.addMapLayer(second, False)
    group.addLayer(first)
    group.addLayer(second)
    first.setCustomProperty("rana/data_sync_state", "dirty")
    second.setCustomProperty("rana/data_sync_state", "dirty")
    with make_layer_removal_prompt(project, CONTINUE_WITHOUT_SYNCING) as (
        prompt,
        communication,
        _sync,
    ):
        prompt.connect()
        try:
            prompt.on_layers_will_be_removed([first.id()])
            assert len(communication.shown) == 1

            project.removeMapLayer(first.id())
            qgis_application.processEvents()
            assert len(communication.shown) == 1

            project.removeMapLayer(second.id())
            qgis_application.processEvents()
            assert len(communication.shown) == 2
        finally:
            prompt.disconnect()


def test_removing_group_with_dirty_layer_of_other_file_prompts_for_that_file(
    qgis_application,
):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    bar = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "bar", "memory"), "bar.gpkg"
    )
    project.addMapLayer(bar, False)
    bar_group = add_file_group(root, "bar.gpkg", bar)
    foo = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "foo", "memory"), "foo.gpkg"
    )
    project.addMapLayer(foo, False)
    foo.setCustomProperty("rana/data_sync_state", "dirty")
    bar_group.addLayer(foo)
    with make_layer_removal_prompt(project, SYNC_NOW) as (
        prompt,
        communication,
        sync,
    ):
        prompt.connect()
        try:
            root.removeChildNode(bar_group)
            qgis_application.processEvents()

            assert len(communication.shown) == 1
            assert sync.data_groups == ["foo.gpkg"]
        finally:
            prompt.disconnect()


def test_detached_group_prompt_covers_dirty_layer_dragged_out_of_it(
    qgis_application,
):
    project = QgsProject.instance()
    project.clear()
    root = project.layerTreeRoot()
    assert root is not None
    wrapper = QgsLayerTreeGroup("wrapper")
    group = wrapper.addGroup("file.gpkg")
    assert group is not None
    group.setCustomProperty("rana/project_id", "project")
    group.setCustomProperty(GROUP_FILE_ID_KEY, "file.gpkg")
    kept = add_file_layer(project, "kept", "file.gpkg")
    dragged = add_file_layer(project, "dragged", "file.gpkg", dirty_style=True)
    other = add_file_layer(project, "other", "other.gpkg", dirty_style=True)
    group.addLayer(kept)
    group.addLayer(dragged)
    node = group.findLayer(dragged.id())
    root.addGroup("elsewhere").insertChildNode(0, node.clone())
    group.removeChildNode(node)
    root.addLayer(other)
    try:
        with (
            build_provider(project, root, qgis_application) as (provider, _view),
            ChoiceRecorder(close_sync_prompt, SYNC_NOW) as communication,
        ):
            dispatched = []
            dispatch_style_items = provider.dispatch_style_items

            def record_and_dispatch(items):
                dispatched.extend(items)
                return dispatch_style_items(items)

            provider.dispatch_style_items = record_and_dispatch
            project_close = ProjectCloseSyncPrompt(project, provider)
            prompt = LayerRemovalSyncPrompt(project, provider, project_close)
            prompt.connect()
            try:
                # The tree hook never sees a detached group, so this calls the
                # method the detached-group branch of the hook uses.
                prompt.queue_prompt_for_layer_ids({kept.id()}, scan_root=wrapper)
                qgis_application.processEvents()
            finally:
                prompt.disconnect()

        assert len(communication.shown) == 1
        assert len(dispatched) == 1
        assert {dragged.id(), kept.id()} <= dispatched[0].layer_ids
        assert other.id() not in dispatched[0].layer_ids

        task = StyleUploadTask([])
        task.rana_sync_keys = [sync_key("project", "file.gpkg")]
        loader, _communication = make_loader()
        loader.handle_sync_completed(
            task,
            STYLE_DIRTY_PROPERTY,
            "Styles saved to Rana.",
            [],
            cleared_layer_ids=dispatched[0].layer_ids,
        )
        assert not has_unsynced_style(dragged)
        assert has_unsynced_style(other)
    finally:
        project.clear()


def make_bar_group_with_dropped_foo_layer(project, root, bar_dirty: bool):
    """Return a bar file group holding a dirty foo layer dropped into it."""
    bar = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "bar", "memory"), "bar.gpkg"
    )
    foo = make_linked_layer(
        QgsVectorLayer("Point?crs=EPSG:4326", "foo", "memory"), "foo.gpkg"
    )
    project.addMapLayer(bar, False)
    project.addMapLayer(foo, False)
    if bar_dirty:
        bar.setCustomProperty("rana/data_sync_state", "dirty")
    foo.setCustomProperty("rana/data_sync_state", "dirty")
    bar_group = add_file_group(root, "bar.gpkg", bar)
    bar_group.addLayer(foo)
    return bar, foo, bar_group


def test_removing_dirty_bar_layer_prompts_only_for_bar_when_foo_was_dropped_in(
    qgis_application,
):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    bar, _foo, bar_group = make_bar_group_with_dropped_foo_layer(
        project, root, bar_dirty=True
    )
    with make_layer_removal_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()
        try:
            bar_group.removeChildNode(bar_group.findLayer(bar.id()))
            qgis_application.processEvents()
        finally:
            prompt.disconnect()

    assert len(communication.shown) == 1
    assert sync.data_groups == ["bar.gpkg"]


def test_removing_clean_bar_layer_does_not_prompt_for_dropped_dirty_foo(
    qgis_application,
):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    bar, _foo, bar_group = make_bar_group_with_dropped_foo_layer(
        project, root, bar_dirty=False
    )
    with make_layer_removal_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()
        try:
            bar_group.removeChildNode(bar_group.findLayer(bar.id()))
            qgis_application.processEvents()
        finally:
            prompt.disconnect()

    assert communication.shown == []
    assert sync.data_groups == []


def test_removing_dropped_foo_layer_reports_foo_and_not_bar(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    assert root is not None
    _bar, foo, bar_group = make_bar_group_with_dropped_foo_layer(
        project, root, bar_dirty=False
    )
    with make_layer_removal_prompt(project, SYNC_NOW) as (prompt, communication, sync):
        prompt.connect()
        try:
            bar_group.removeChildNode(bar_group.findLayer(foo.id()))
            qgis_application.processEvents()
        finally:
            prompt.disconnect()

    assert len(communication.shown) == 1
    assert sync.data_groups == ["foo.gpkg"]
