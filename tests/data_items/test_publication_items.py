from unittest.mock import MagicMock, patch

import pytest
from qgis.core import Qgis, QgsDataItem, QgsProject, QgsVectorLayer

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.data_items.publication_items import (
    PublicationOpenKind,
    RanaPublicationDataItem,
    RanaPublicationFolderDataItem,
    RanaPublicationLayerDataItem,
    RanaPublicationsDataItem,
    build_layer_items,
    collect_publication_layers,
    confirm_and_refresh_stale_publications,
    open_publication_items,
    open_publication_items_when_populated,
    publication_open_kind,
    refresh_publication_scope,
)
from rana_qgis_plugin.data_items.rana_actions import RanaAction
from rana_qgis_plugin.icons import publications_icon
from rana_qgis_plugin.layer_management.layer_dirty_flags import STYLE_DIRTY_PROPERTY
from rana_qgis_plugin.layer_management.layer_manager import (
    GROUP_PROJECT_ID_KEY,
    GROUP_PUBLICATION_ID_KEY,
    PUBLICATION_VERSION_KEY,
    RanaPublicationLayerRef,
    set_rana_refs,
    stamp_publication_version,
)
from rana_qgis_plugin.loader import Loader
from rana_qgis_plugin.network_manager import NetworkUnavailableError
from rana_qgis_plugin.utils.api import RanaFetchError
from rana_qgis_plugin.utils.data_models import DataType, PathSegment

MAP_SEGMENT = PathSegment("map:1", "Map")

REFRESH_PROJECT = {"id": "project-id", "name": "Project"}
REFRESH_PUBLICATION = {"id": "publication-id", "name": "Publication"}


@pytest.mark.parametrize(
    ("data_type", "layer_in_file", "expected"),
    [
        ("vector", "roads", PublicationOpenKind.VECTOR_LAYER),
        ("vector", None, None),
        ("raster", None, PublicationOpenKind.RASTER),
        ("raster", "band", PublicationOpenKind.RASTER),
        ("scenario", "result", PublicationOpenKind.SCENARIO_WMS),
        ("scenario", None, None),
        ("threedi_schematisation", "model", None),
        ("other", "layer", None),
    ],
)
def test_publication_open_kind(data_type, layer_in_file, expected):
    layer = {"layer_in_file": layer_in_file} if layer_in_file else {}
    file = {"data_type": data_type}

    assert publication_open_kind(layer, file) is expected


def make_parent():
    return QgsDataItem(Qgis.BrowserItemType.Custom, None, "Rana", "Rana")


PROJECT = {"id": "project-id", "name": "Project", "slug": "project"}
PUBLICATION = {"id": "publication-id", "name": "Publication"}
PUBLICATION_VERSION = 3


def make_built_publication(loader=None, built_version=PUBLICATION_VERSION):
    publication = RanaPublicationDataItem(
        make_parent(), loader or MagicMock(), PROJECT, PUBLICATION, ApiErrorSignals()
    )
    publication.built_version = built_version
    return publication


def make_layer_item(
    loader, file, layer_in_file="roads", style_id=None, publication=None
):
    layer = {"name": "Layer", "file_path": "file-id"}
    if layer_in_file is not None:
        layer["layer_in_file"] = layer_in_file
    if style_id is not None:
        layer["properties"] = {"style_id": style_id}
    return RanaPublicationLayerDataItem(
        make_parent(),
        loader,
        layer,
        file,
        "map:1/0:Layer",
        publication or make_built_publication(loader),
        [MAP_SEGMENT],
        PathSegment("0:Layer", "Layer"),
    )


def test_layer_with_openable_file_offers_enabled_open_action(qgis_application):
    loader = MagicMock()
    item = make_layer_item(loader, {"id": "file-id", "data_type": "vector"})

    assert item.toolTip() == ""
    actions = item.actions(None)
    assert len(actions) == 1
    assert actions[0].text() == RanaAction.OPEN_IN_QGIS.value
    assert actions[0].isEnabled()

    actions[0].trigger()

    loader.open_publication_layers.assert_called_once()


@pytest.mark.parametrize(
    ("data_type", "layer_in_file"),
    [
        ("vector", None),
        ("threedi_schematisation", "model"),
    ],
)
def test_layer_with_unsupported_file_offers_disabled_open_action(
    qgis_application, data_type, layer_in_file
):
    loader = MagicMock()
    item = make_layer_item(
        loader,
        {"id": "file-id", "data_type": data_type},
        layer_in_file=layer_in_file,
    )

    actions = item.actions(None)
    assert len(actions) == 1
    assert actions[0].text() == RanaAction.OPEN_IN_QGIS.value
    assert not actions[0].isEnabled()
    assert actions[0].toolTip() == (
        f"Opening {data_type} from a publication is not supported"
    )


def test_layer_without_file_is_marked_not_found(qgis_application):
    item = make_layer_item(MagicMock(), None)

    assert item.toolTip() == "File not found"
    assert item.actions(None) == []


def test_double_click_with_openable_file_opens_and_returns_true(qgis_application):
    loader = MagicMock()
    item = make_layer_item(loader, {"id": "file-id", "data_type": "vector"})

    assert item.handleDoubleClick() is True
    loader.open_publication_layers.assert_called_once()


def test_double_click_with_unsupported_file_warns_and_opens_nothing(qgis_application):
    loader = MagicMock()
    item = make_layer_item(
        loader, {"id": "file-id", "data_type": "threedi_schematisation"}
    )

    assert item.handleDoubleClick() is True
    loader.open_publication_layers.assert_not_called()
    loader.communication.bar_warn.assert_called_once_with(
        "Opening threedi_schematisation from a publication is not supported"
    )


def test_double_click_without_file_warns_and_opens_nothing(qgis_application):
    loader = MagicMock()
    item = make_layer_item(loader, None)

    assert item.handleDoubleClick() is True
    loader.open_publication_layers.assert_not_called()
    loader.communication.bar_warn.assert_called_once_with(
        "Could not open Layer: file not found."
    )


def layer_node(name, file_path="file-id"):
    return {"type": "layer", "name": name, "file_path": file_path}


def folder_node(name, layers):
    return {"type": "folder", "name": name, "layers": layers}


def test_build_layer_items_preserves_api_order(qgis_application):
    parent = make_parent()
    layers = [
        layer_node("Zebra"),
        folder_node("Middle", []),
        layer_node("Alpha"),
    ]
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}

    items = build_layer_items(
        parent, MagicMock(), layers, files, make_built_publication(), []
    )

    assert [item.name() for item in items] == ["Zebra", "Middle", "Alpha"]
    assert isinstance(items[1], RanaPublicationFolderDataItem)
    assert isinstance(items[0], RanaPublicationLayerDataItem)


def test_build_layer_items_sort_keys_keep_api_order_beyond_nine_items(qgis_application):
    layers = [layer_node(f"Layer {index}") for index in range(12)]
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}

    items = build_layer_items(
        make_parent(), MagicMock(), layers, files, make_built_publication(), []
    )

    by_sort_key = sorted(items, key=lambda item: item.sortKey())
    assert [item.name() for item in by_sort_key] == [f"Layer {i}" for i in range(12)]


def test_map_sort_keys_keep_api_order_beyond_nine_maps(qgis_application):
    version = {
        "version": 1,
        "maps": [
            {"map_id": index, "name": f"Map {index}", "layers": []}
            for index in range(12)
        ],
    }
    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_publication_version_details",
            return_value=version,
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_publication_version_files",
            return_value={"items": []},
        ),
    ):
        maps = make_publication_item().createChildren()

    by_sort_key = sorted(maps, key=lambda item: item.sortKey())
    assert [item.name() for item in by_sort_key] == [f"Map {i}" for i in range(12)]


def test_same_name_folder_and_layer_get_unique_paths(qgis_application):
    parent = make_parent()
    layers = [folder_node("Same", []), layer_node("Same")]
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}

    items = build_layer_items(
        parent, MagicMock(), layers, files, make_built_publication(), []
    )

    assert items[0].path() != items[1].path()


def test_same_name_folders_get_unique_paths(qgis_application):
    parent = make_parent()
    layers = [folder_node("Same", []), folder_node("Same", [])]

    items = build_layer_items(
        parent, MagicMock(), layers, {}, make_built_publication(), []
    )

    assert items[0].path() != items[1].path()


def test_same_name_sibling_layers_get_distinct_segments(qgis_application):
    parent = make_parent()
    layers = [layer_node("Same"), layer_node("Same")]
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}

    items = build_layer_items(
        parent, MagicMock(), layers, files, make_built_publication(), [MAP_SEGMENT]
    )

    assert [item.layer_segment for item in items] == [
        PathSegment("0:Same", "Same"),
        PathSegment("1:Same", "Same"),
    ]


def test_same_name_sibling_maps_get_distinct_keys(qgis_application):
    version = {
        "version": 1,
        "maps": [
            {"map_id": 7, "name": "Map", "layers": []},
            {"map_id": 8, "name": "Map", "layers": [layer_node("Layer")]},
            {"map_id": 9, "name": "a/b", "layers": []},
        ],
    }
    files = {"items": [{"file": {"id": "file-id", "data_type": "vector"}, "ref": "r"}]}
    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_publication_version_details",
            return_value=version,
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_publication_version_files",
            return_value=files,
        ),
    ):
        maps = make_publication_item().createChildren()

    assert maps[0].path() != maps[1].path()
    assert maps[1].path().endswith("/1:Map")
    assert maps[2].path().endswith(f"/2:{QgsDataItem.pathComponent('a/b')}")
    layer = maps[1].children()[0]
    assert layer.parent_segments == [PathSegment("1:Map", "Map")]
    assert layer.layer_segment == PathSegment("0:Layer", "Layer")


def test_slash_in_name_does_not_add_path_levels(qgis_application):
    parent = make_parent()
    layers = [layer_node("a/b")]
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}

    items = build_layer_items(
        parent, MagicMock(), layers, files, make_built_publication(), []
    )

    expected = f"{parent.path()}/0:{QgsDataItem.pathComponent('a/b')}"
    assert items[0].path() == expected


def test_nested_folders_build_child_layers(qgis_application):
    parent = make_parent()
    layers = [folder_node("Outer", [folder_node("Inner", [layer_node("Deep")])])]
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}

    items = build_layer_items(
        parent, MagicMock(), layers, files, make_built_publication(), []
    )

    outer = items[0]
    assert outer.name() == "Outer"
    inner = outer.children()[0]
    assert inner.name() == "Inner"
    deep = inner.children()[0]
    assert deep.name() == "Deep"
    assert deep.file == files["file-id"]


def test_layer_with_unknown_file_path_is_missing(qgis_application):
    parent = make_parent()
    items = build_layer_items(
        parent,
        MagicMock(),
        [layer_node("Lost", "no-such-file")],
        {},
        make_built_publication(),
        [],
    )

    assert isinstance(items[0], RanaPublicationLayerDataItem)
    assert items[0].file is None
    assert items[0].toolTip() == "File not found"


def openable_layer_node(name):
    return {**layer_node(name), "layer_in_file": "roads"}


def make_folder_with_nodes(nodes, files, is_map=False):
    folder = RanaPublicationFolderDataItem(
        make_parent(), MagicMock(), "Map", "map:1", [], is_map=is_map
    )
    for child in build_layer_items(
        folder, MagicMock(), nodes, files, make_built_publication(), []
    ):
        folder.addChildItem(child)
    return folder


def test_folder_open_action_opens_openable_layers(qgis_application):
    loader = MagicMock()
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}
    folder = RanaPublicationFolderDataItem(make_parent(), loader, "Map", "map:1", [])
    folder.addChildItem(make_layer_item(loader, files["file-id"]))

    actions = folder.actions(None)
    assert len(actions) == 1
    assert actions[0].text() == RanaAction.OPEN_IN_QGIS.value
    assert actions[0].isEnabled()

    actions[0].trigger()

    loader.open_publication_layers.assert_called_once()
    loader.communication.bar_info.assert_not_called()


@pytest.mark.parametrize(
    ("nodes", "files", "expected"),
    [
        (
            [openable_layer_node("A")],
            {"file-id": {"id": "file-id", "data_type": "vector"}},
            True,
        ),
        (
            [folder_node("Sub", [openable_layer_node("Deep")])],
            {"file-id": {"id": "file-id", "data_type": "raster"}},
            True,
        ),
        (
            [layer_node("Schema")],
            {"file-id": {"id": "file-id", "data_type": "threedi_schematisation"}},
            False,
        ),
        ([layer_node("Lost", "no-such-file")], {}, False),
        ([folder_node("Empty", [])], {}, False),
    ],
)
def test_folder_open_enabled_only_with_openable_descendant(
    qgis_application, nodes, files, expected
):
    folder = make_folder_with_nodes(nodes, files, is_map=True)

    assert open_action(folder).isEnabled() is expected


def test_publication_open_enabled_while_children_unfetched(qgis_application):
    item = make_publication_item()

    assert item.state() != Qgis.BrowserItemState.Populated
    assert open_action(item).isEnabled()


def test_populated_publication_open_disabled_without_openable_layers(qgis_application):
    item = make_populated_publication_item()

    assert not open_action(item).isEnabled()


def test_populated_publication_open_enabled_with_openable_layer(qgis_application):
    item = make_populated_publication_item()
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}
    item.addChildItem(
        make_folder_with_nodes([openable_layer_node("A")], files, is_map=True)
    )

    assert open_action(item).isEnabled()


def test_collect_layers_expands_folders_and_skips_missing_files(qgis_application):
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}
    map_item = RanaPublicationFolderDataItem(
        make_parent(), MagicMock(), "Map", "map:1", [], is_map=True
    )
    nodes = [
        layer_node("A"),
        {"type": "folder", "name": "Sub", "layers": [layer_node("B")]},
        layer_node("Lost", "no-such-file"),
    ]
    for child in build_layer_items(
        map_item, MagicMock(), nodes, files, make_built_publication(), []
    ):
        map_item.addChildItem(child)

    layers = collect_publication_layers([map_item])

    assert [layer.name() for layer in layers] == ["A", "B"]


def test_collect_layers_deduplicates_direct_and_inherited_selection(qgis_application):
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}
    map_item = RanaPublicationFolderDataItem(
        make_parent(), MagicMock(), "Map", "map:1", [], is_map=True
    )
    for child in build_layer_items(
        map_item, MagicMock(), [layer_node("A")], files, make_built_publication(), []
    ):
        map_item.addChildItem(child)
    layer = map_item.children()[0]

    assert collect_publication_layers([map_item, layer]) == [layer]


def test_bulk_open_opens_only_openable_layers_and_reports_skipped(qgis_application):
    loader = MagicMock()
    files = {
        "file-id": {"id": "file-id", "data_type": "vector"},
        "raster-id": {"id": "raster-id", "data_type": "raster"},
        "other-id": {"id": "other-id", "data_type": "threedi_schematisation"},
    }
    nodes = [
        openable_layer_node("A"),
        {
            "type": "folder",
            "name": "Sub",
            "layers": [
                {**layer_node("B", "raster-id")},
                layer_node("NoLayerInFile"),
                layer_node("Other", "other-id"),
            ],
        },
        layer_node("Missing", "no-such-file"),
    ]
    map_item = RanaPublicationFolderDataItem(
        make_parent(), loader, "Map", "map:1", [], is_map=True
    )
    for child in build_layer_items(
        map_item, loader, nodes, files, make_built_publication(loader), []
    ):
        map_item.addChildItem(child)

    open_publication_items(loader, [map_item])

    requests = loader.open_publication_layers.call_args.args[0]
    assert [request.file_data.display_name for request in requests] == ["A", "B"]
    loader.communication.bar_info.assert_called_once_with(
        "Skipped 3 layer(s) that cannot be opened from the publication"
    )


def test_bulk_open_without_skipped_layers_reports_nothing(qgis_application):
    loader = MagicMock()
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}
    map_item = RanaPublicationFolderDataItem(
        make_parent(), loader, "Map", "map:1", [], is_map=True
    )
    for child in build_layer_items(
        map_item,
        loader,
        [openable_layer_node("A")],
        files,
        make_built_publication(loader),
        [],
    ):
        map_item.addChildItem(child)

    open_publication_items(loader, [map_item])

    loader.open_publication_layers.assert_called_once()
    loader.communication.bar_info.assert_not_called()


def make_bulk_open_map(loader, layer_file_ids):
    files = {
        file_id: {"id": file_id, "data_type": "vector"}
        for file_id in set(layer_file_ids)
    }
    map_item = RanaPublicationFolderDataItem(
        make_parent(), loader, "Map", "map:1", [], is_map=True
    )
    nodes = [
        {**layer_node(f"L{i}", file_id), "layer_in_file": "roads"}
        for i, file_id in enumerate(layer_file_ids)
    ]
    for child in build_layer_items(
        map_item, loader, nodes, files, make_built_publication(loader), []
    ):
        map_item.addChildItem(child)
    return map_item


def test_bulk_open_sends_all_layers_to_the_loader_at_once(qgis_application):
    loader = MagicMock()
    file_ids = [f"file-{i}" for i in range(3)] * 2
    map_item = make_bulk_open_map(loader, file_ids)

    open_publication_items(loader, [map_item])

    loader.open_publication_layers.assert_called_once()
    requests = loader.open_publication_layers.call_args.args[0]
    assert [request.file_data.display_name for request in requests] == [
        f"L{i}" for i in range(6)
    ]


def make_publication_item(error_signals=None, publication=None, latest_version=None):
    return RanaPublicationDataItem(
        make_parent(),
        MagicMock(),
        {"id": "project-id", "slug": "project"},
        publication or {"id": "publication-id", "name": "Publication"},
        error_signals or ApiErrorSignals(),
        latest_version=latest_version,
    )


def test_version_synced_patches_matching_leaf_and_built_version(qgis_application):
    publication = make_publication_item()
    layer = make_layer_item(
        publication.loader,
        {"id": "file-id", "data_type": "vector"},
        style_id="old-style",
        publication=publication,
    )
    publication.addChildItem(layer)
    publication.built_version = 3
    publication.setState(Qgis.BrowserItemState.Populated)

    publication.on_version_synced(
        "publication-id", 3, 4, {"map:1/0:Layer": "new-style"}
    )

    assert layer.layer["properties"]["style_id"] == "new-style"
    assert publication.built_version == 4


def test_version_synced_skips_item_that_is_not_populated(qgis_application):
    publication = make_publication_item()
    layer = make_layer_item(
        publication.loader,
        {"id": "file-id", "data_type": "vector"},
        style_id="old-style",
        publication=publication,
    )
    publication.addChildItem(layer)
    publication.built_version = 3

    publication.on_version_synced(
        "publication-id", 3, 4, {"map:1/0:Layer": "new-style"}
    )

    assert layer.layer["properties"]["style_id"] == "old-style"
    assert publication.built_version == 3


def test_version_synced_skips_item_built_from_other_version(qgis_application):
    publication = make_publication_item()
    layer = make_layer_item(
        publication.loader,
        {"id": "file-id", "data_type": "vector"},
        style_id="old-style",
        publication=publication,
    )
    publication.addChildItem(layer)
    publication.built_version = 5
    publication.setState(Qgis.BrowserItemState.Populated)

    publication.on_version_synced(
        "publication-id", 3, 4, {"map:1/0:Layer": "new-style"}
    )

    assert layer.layer["properties"]["style_id"] == "old-style"
    assert publication.built_version == 5


def test_version_synced_ignores_other_publications(qgis_application):
    publication = make_publication_item()
    layer = make_layer_item(
        publication.loader,
        {"id": "file-id", "data_type": "vector"},
        style_id="old-style",
        publication=publication,
    )
    publication.addChildItem(layer)
    publication.built_version = 3

    publication.setState(Qgis.BrowserItemState.Populated)

    publication.on_version_synced(
        "other-publication-id", 3, 4, {"map:1/0:Layer": "new-style"}
    )

    assert layer.layer["properties"]["style_id"] == "old-style"
    assert publication.built_version == 3


def test_version_synced_leaves_unmatched_leaves_untouched(qgis_application):
    publication = make_publication_item()
    layer = make_layer_item(
        publication.loader,
        {"id": "file-id", "data_type": "vector"},
        style_id="old-style",
        publication=publication,
    )
    publication.addChildItem(layer)

    publication.setState(Qgis.BrowserItemState.Populated)
    publication.built_version = 3

    publication.on_version_synced(
        "publication-id", 3, 4, {"map:1/0:other-layer": "new-style"}
    )

    assert layer.layer["properties"]["style_id"] == "old-style"
    assert publication.built_version == 4


def test_publication_create_children_builds_maps_and_resolves_files(qgis_application):
    version = {
        "version": 3,
        "maps": [
            {
                "map_id": 7,
                "name": "Map",
                "layers": [layer_node("Layer", "file-id")],
            }
        ],
    }
    files = {
        "items": [{"file": {"id": "file-id", "data_type": "vector"}, "ref": "ref-1"}]
    }
    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_publication_version_details",
            return_value=version,
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_publication_version_files",
            return_value=files,
        ),
    ):
        item = make_publication_item()
        children = item.createChildren()

    assert children[0].path().endswith("/0:Map")
    assert children[0].children()[0].file == {
        "id": "file-id",
        "data_type": "vector",
        "ref": "ref-1",
    }
    assert children[0].children()[0].parent_segments == [PathSegment("0:Map", "Map")]


def test_publication_version_network_error_reports_connection_loss(qgis_application):
    signals = ApiErrorSignals()
    connection_lost = MagicMock()
    signals.connection_lost.connect(connection_lost)
    with patch(
        "rana_qgis_plugin.data_items.publication_items.get_publication_version_details",
        side_effect=NetworkUnavailableError(),
    ):
        children = make_publication_item(signals).createChildren()

    assert children[0].name() == "No connection to Rana"
    connection_lost.assert_called_once()


def test_publication_without_published_version_is_not_an_error(qgis_application):
    signals = ApiErrorSignals()
    fetch_error = MagicMock()
    signals.fetch_error_occurred.connect(fetch_error)
    error = RanaFetchError("Not found", "url", {}, status_code=404)
    with patch(
        "rana_qgis_plugin.data_items.publication_items.get_publication_version_details",
        side_effect=error,
    ):
        children = make_publication_item(signals).createChildren()

    assert children == []
    fetch_error.assert_not_called()


def test_publication_version_error_reports_fetch_error(qgis_application):
    signals = ApiErrorSignals()
    fetch_error = MagicMock()
    signals.fetch_error_occurred.connect(fetch_error)
    error = RanaFetchError("Failed", "url", {}, status_code=500)
    with patch(
        "rana_qgis_plugin.data_items.publication_items.get_publication_version_details",
        side_effect=error,
    ):
        children = make_publication_item(signals).createChildren()

    assert children[0].name() == "Failed to load publication"
    fetch_error.assert_called_once()


def test_publication_files_error_reports_fetch_error(qgis_application):
    signals = ApiErrorSignals()
    fetch_error = MagicMock()
    signals.fetch_error_occurred.connect(fetch_error)
    error = RanaFetchError("Failed", "url", {}, status_code=500)
    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_publication_version_details",
            return_value={"version": 3, "maps": []},
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_publication_version_files",
            side_effect=error,
        ),
    ):
        children = make_publication_item(signals).createChildren()

    assert children[0].name() == "Failed to load publication"
    fetch_error.assert_called_once()


def make_populated_publication_item(built_version=3, signals=None):
    version = {"version": built_version, "maps": []}
    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_publication_version_details",
            return_value=version,
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_publication_version_files",
            return_value={"items": []},
        ),
    ):
        item = make_publication_item(signals)
        item.createChildren()
        item.setState(Qgis.BrowserItemState.Populated)
    return item


def renamed_publication(name="Renamed"):
    return {"id": "publication-id", "name": name}


def test_equal_keeps_identical_unpopulated_item(qgis_application):
    kept = make_publication_item()

    assert make_publication_item().equal(kept) is True


def test_equal_renames_kept_unpopulated_item(qgis_application):
    kept = make_publication_item()
    fresh = renamed_publication()
    new = make_publication_item(publication=fresh)

    assert new.equal(kept) is True
    assert kept.name() == "Renamed"
    assert kept.publication is fresh


def test_equal_keeps_populated_item_when_version_matches(qgis_application):
    kept = make_populated_publication_item(built_version=3)

    assert make_publication_item(latest_version=3).equal(kept) is True


def test_equal_does_no_network_calls(qgis_application):
    kept = make_populated_publication_item(built_version=3)

    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_publication_version_details"
        ) as details,
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_latest_publication_version_number"
        ) as latest,
    ):
        make_publication_item(latest_version=4).equal(kept)

    details.assert_not_called()
    latest.assert_not_called()


def test_equal_renames_kept_populated_item_when_version_matches(qgis_application):
    kept = make_populated_publication_item(built_version=3)
    fresh = renamed_publication()
    new = make_publication_item(publication=fresh, latest_version=3)

    assert new.equal(kept) is True
    assert kept.name() == "Renamed"
    assert kept.publication is fresh


def test_equal_rejects_populated_item_when_version_differs(qgis_application):
    kept = make_populated_publication_item(built_version=3)
    new = make_publication_item(publication=renamed_publication(), latest_version=4)

    assert new.equal(kept) is False
    assert kept.name() == "Publication"


def test_equal_keeps_open_outdated_item_and_updates_marker(qgis_application):
    layer = QgsVectorLayer("Point", "Opened", "memory")
    set_rana_refs(
        layer,
        RanaPublicationLayerRef(
            "project-id", "publication-id", "file-id", "map:1/0:Layer"
        ),
    )
    stamp_publication_version(layer, 3)
    QgsProject.instance().addMapLayer(layer)
    try:
        kept = make_populated_publication_item(built_version=3)
        fresh = make_publication_item(latest_version=4)

        assert fresh.equal(kept) is True
        assert kept.built_version == 3
        assert kept.latest_version == 4
        assert kept.is_outdated() is True
        assert kept.icon().cacheKey() != publications_icon.cacheKey()
        # A transient unknown fetch must not erase the known latest version.
        assert make_publication_item(latest_version=None).equal(kept) is True
        assert kept.latest_version == 4
        assert kept.is_outdated() is True
        assert next(
            action
            for action in kept.actions(None)
            if action.text() == RanaAction.REFRESH.value
        ).isEnabled()
    finally:
        QgsProject.instance().removeMapLayer(layer.id())


def test_open_up_to_date_publication_keeps_refresh_enabled(qgis_application):
    layer = QgsVectorLayer("Point", "Opened", "memory")
    set_rana_refs(
        layer,
        RanaPublicationLayerRef(
            "project-id", "publication-id", "file-id", "map:1/0:Layer"
        ),
    )
    stamp_publication_version(layer, 3)
    QgsProject.instance().addMapLayer(layer)
    try:
        item = make_publication_item(latest_version=3)
        assert item.is_outdated() is False
        assert next(
            action
            for action in item.actions(None)
            if action.text() == RanaAction.REFRESH.value
        ).isEnabled()
    finally:
        QgsProject.instance().removeMapLayer(layer.id())


def test_equal_is_symmetric_when_version_differs(qgis_application):
    kept = make_populated_publication_item(built_version=3)
    new = make_publication_item(latest_version=4)

    assert kept.equal(new) is False


def test_equal_rejects_populated_item_after_failed_build(qgis_application):
    signals = ApiErrorSignals()
    error = RanaFetchError("Not found", "url", {}, status_code=404)
    with patch(
        "rana_qgis_plugin.data_items.publication_items.get_publication_version_details",
        side_effect=error,
    ):
        kept = make_publication_item(signals)
        kept.createChildren()
        kept.setState(Qgis.BrowserItemState.Populated)
    assert kept.built_version is None

    assert make_publication_item(latest_version=1).equal(kept) is False


def test_equal_keeps_populated_item_when_latest_version_unknown(qgis_application):
    kept = make_populated_publication_item(built_version=3)

    assert make_publication_item(latest_version=None).equal(kept) is True


def test_publications_children_carry_latest_version(qgis_application):
    publications = {"items": [{"id": "1", "name": "A"}, {"id": "2", "name": "B"}]}
    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_project_publications",
            return_value=publications,
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_latest_publication_version_number",
            side_effect=lambda publication_id: {"1": 5, "2": None}[publication_id],
        ),
    ):
        children = make_publications_item().createChildren()

    assert [child.latest_version for child in children] == [5, None]


def test_publications_children_survive_latest_version_failure(qgis_application):
    publications = {"items": [{"id": "1", "name": "A"}, {"id": "2", "name": "B"}]}
    error = RanaFetchError("Failed", "url", {}, status_code=500)
    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_project_publications",
            return_value=publications,
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_latest_publication_version_number",
            side_effect=[NetworkUnavailableError(), error],
        ),
    ):
        children = make_publications_item().createChildren()

    assert [child.latest_version for child in children] == [None, None]


def test_open_in_rana_action_opens_web_url(qgis_application):
    item = make_publication_item()
    action = next(
        a for a in item.actions(None) if a.text() == RanaAction.OPEN_IN_BROWSER.value
    )

    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.base_url",
            return_value="https://rana",
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_tenant_id",
            return_value="tenant",
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.QDesktopServices.openUrl"
        ) as open_url,
    ):
        action.trigger()

    open_url.assert_called_once()
    assert open_url.call_args.args[0].toString() == (
        "https://rana/tenant/projects/project?tab=3&publication=publication-id"
    )


def test_publication_info_action_opens_publication_info_dialog(qgis_application):
    parent = make_parent()
    item = make_publication_item()
    actions = {a.text(): a for a in item.actions(parent)}

    main_window = make_parent()

    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.PublicationInfoDialog"
        ) as dialog_class,
        patch(
            "rana_qgis_plugin.data_items.publication_items.resolve_parent",
            return_value=main_window,
        ),
    ):
        actions[RanaAction.PUBLICATION_INFO.value].trigger()

    dialog_class.assert_called_once_with(
        item.publication, item.project, item.error_signals, item.loader, main_window
    )
    dialog_class.return_value.exec.assert_called_once()


def open_action(item):
    return next(
        a for a in item.actions(None) if a.text() == RanaAction.OPEN_IN_QGIS.value
    )


def test_open_action_opens_immediately_when_populated(qgis_application):
    item = make_populated_publication_item()
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}
    item.addChildItem(
        make_folder_with_nodes([openable_layer_node("A")], files, is_map=True)
    )

    with patch(
        "rana_qgis_plugin.data_items.publication_items.open_publication_items"
    ) as open_items:
        open_action(item).trigger()

    open_items.assert_called_once_with(item.loader, [item])


def test_open_action_populates_in_background_then_opens_once(qgis_application):
    item = make_publication_item()

    with (
        patch.object(item, "populate") as populate,
        patch(
            "rana_qgis_plugin.data_items.publication_items.open_publication_items"
        ) as open_items,
    ):
        open_action(item).trigger()
        open_action(item).trigger()

        populate.assert_called_once_with()
        open_items.assert_not_called()

        item.setState(Qgis.BrowserItemState.Populating)
        open_items.assert_not_called()

        item.setState(Qgis.BrowserItemState.Populated)
        item.setState(Qgis.BrowserItemState.NotPopulated)
        item.setState(Qgis.BrowserItemState.Populated)

    open_items.assert_called_once_with(item.loader, [item])
    assert item.open_pending is False


def test_refresh_action_depopulates_then_refreshes(qgis_application):
    item = make_publication_item()
    action = next(a for a in item.actions(None) if a.text() == RanaAction.REFRESH.value)

    with (
        patch.object(item, "depopulate") as depopulate,
        patch.object(item, "refresh") as refresh,
    ):
        action.trigger()

    depopulate.assert_called_once()
    refresh.assert_called_once()


def make_publications_item(error_signals=None):
    return RanaPublicationsDataItem(
        make_parent(),
        MagicMock(),
        {"id": "project-id", "slug": "project"},
        error_signals or ApiErrorSignals(),
    )


def test_publications_children_are_sorted_by_name(qgis_application):
    publications = {
        "items": [
            {"id": "2", "name": "beta"},
            {"id": "3", "name": "Gamma"},
            {"id": "1", "name": "Alpha"},
        ]
    }
    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_project_publications",
            return_value=publications,
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_latest_publication_version_number",
            return_value=1,
        ),
    ):
        children = make_publications_item().createChildren()

    assert [child.name() for child in children] == ["Alpha", "beta", "Gamma"]
    assert all(isinstance(child, RanaPublicationDataItem) for child in children)


def test_publications_network_error_reports_connection_loss(qgis_application):
    signals = ApiErrorSignals()
    connection_lost = MagicMock()
    signals.connection_lost.connect(connection_lost)
    with patch(
        "rana_qgis_plugin.data_items.publication_items.get_project_publications",
        side_effect=NetworkUnavailableError(),
    ):
        children = make_publications_item(signals).createChildren()

    assert children[0].name() == "No connection to Rana"
    connection_lost.assert_called_once()


def test_publications_fetch_error_reports_fetch_error(qgis_application):
    signals = ApiErrorSignals()
    fetch_error = MagicMock()
    signals.fetch_error_occurred.connect(fetch_error)
    error = RanaFetchError("Failed", "url", {}, status_code=500)
    with patch(
        "rana_qgis_plugin.data_items.publication_items.get_project_publications",
        side_effect=error,
    ):
        children = make_publications_item(signals).createChildren()

    assert children[0].name() == "Failed to load publications"
    fetch_error.assert_called_once()


def test_create_publication_action_opens_create_url(qgis_application):
    item = make_publications_item()
    action = next(
        a for a in item.actions(None) if a.text() == RanaAction.CREATE_PUBLICATION.value
    )

    with (
        patch(
            "rana_qgis_plugin.data_items.publication_items.base_url",
            return_value="https://rana",
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.get_tenant_id",
            return_value="tenant",
        ),
        patch(
            "rana_qgis_plugin.data_items.publication_items.QDesktopServices.openUrl"
        ) as open_url,
    ):
        action.trigger()

    open_url.assert_called_once()
    assert open_url.call_args.args[0].toString() == (
        "https://rana/tenant/projects/project?tab=3&creating=true"
    )


def test_publications_refresh_refreshes_collection_and_leaves_unopened_children(
    qgis_application,
):
    QgsProject.instance().clear()
    item = make_publications_item()
    publication = make_publication_item()
    item.addChildItem(publication)
    action = next(a for a in item.actions(None) if a.text() == RanaAction.REFRESH.value)

    with (
        patch.object(item, "refresh") as collection_refresh,
        patch.object(publication, "depopulate") as depopulate,
        patch.object(publication, "refresh") as publication_refresh,
    ):
        action.trigger()

    collection_refresh.assert_called_once()
    # equal() decides during the collection refresh whether it is stale.
    depopulate.assert_not_called()
    publication_refresh.assert_not_called()


def test_publications_refresh_still_refreshes_collection_after_cancel(
    qgis_application,
):
    QgsProject.instance().clear()
    communication = MagicMock()
    communication.custom_ask.return_value = "Cancel"
    loader = MagicMock(communication=communication)
    collection = make_publications_item()
    publication = make_refresh_item(loader)
    collection.addChildItem(publication)
    layer, group = add_refresh_publication_layer()

    with patch.object(collection, "refresh") as collection_refresh:
        refresh_publication_scope(collection)

    communication.custom_ask.assert_called_once()
    collection_refresh.assert_called_once()
    assert layer.id() in QgsProject.instance().mapLayers()
    assert group in QgsProject.instance().layerTreeRoot().findGroups()


def test_publications_populated_sets_update_icon_on_outdated_child(
    qgis_application,
):
    QgsProject.instance().clear()
    collection = make_publications_item()
    publication = make_refresh_item(MagicMock())
    add_refresh_publication_layer(version=1)
    collection.addChildItem(publication)

    assert publication.icon().cacheKey() == publications_icon.cacheKey()

    collection.setState(Qgis.BrowserItemState.Populated)

    assert publication.icon().cacheKey() != publications_icon.cacheKey()


def test_double_click_vector_sends_open_request_to_loader(qgis_application):
    loader = MagicMock()
    file = {"id": "file-id", "data_type": "vector"}
    item = make_layer_item(loader, file, style_id="style-1")

    item.handleDoubleClick()

    loader.open_publication_layers.assert_called_once()
    (request,) = loader.open_publication_layers.call_args.args[0]
    file_data = request.file_data
    assert request.project == PROJECT
    assert request.publication == PUBLICATION
    assert request.publication_version == {
        "publication_id": "publication-id",
        "version": 3,
    }
    assert request.open_kind is PublicationOpenKind.VECTOR_LAYER
    assert file_data.file == file
    assert file_data.data_type is DataType.vector
    assert file_data.parent_segments == [MAP_SEGMENT]
    assert file_data.display_name == "Layer"
    assert file_data.style_id == "style-1"
    assert file_data.layer_in_file == "roads"


def test_double_click_raster_sends_open_request_to_loader(qgis_application):
    loader = MagicMock()
    item = make_layer_item(loader, {"id": "file-id", "data_type": "raster"}, None)

    item.handleDoubleClick()

    loader.open_publication_layers.assert_called_once()
    (request,) = loader.open_publication_layers.call_args.args[0]
    assert request.file_data.data_type is DataType.raster
    assert request.open_kind is PublicationOpenKind.RASTER


def test_double_click_scenario_sends_scenario_wms_request(qgis_application):
    loader = MagicMock()
    file = {"id": "file-id", "data_type": "scenario"}
    item = make_layer_item(loader, file, layer_in_file="result")

    assert item.handleDoubleClick() is True

    loader.open_publication_layers.assert_called_once()
    (request,) = loader.open_publication_layers.call_args.args[0]
    file_data = request.file_data
    assert request.open_kind is PublicationOpenKind.SCENARIO_WMS
    assert request.project == PROJECT
    assert request.publication == PUBLICATION
    assert file_data.file == file
    assert file_data.data_type is DataType.scenario
    assert file_data.layer_in_file == "result"


def test_double_click_nested_layer_passes_folder_segments_in_file_tree(
    qgis_application,
):
    loader = MagicMock()
    publication = make_built_publication(loader)
    map_item = RanaPublicationFolderDataItem(
        publication, loader, "Map", "map:1", [], is_map=True
    )
    layer = {**layer_node("Layer"), "layer_in_file": "roads"}
    nodes = [layer_node("First"), folder_node("Inner", [layer])]
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}
    folder = build_layer_items(
        map_item, loader, nodes, files, publication, [MAP_SEGMENT]
    )[1]

    folder.children()[0].handleDoubleClick()

    (request,) = loader.open_publication_layers.call_args.args[0]
    assert request.file_data.parent_segments == [
        MAP_SEGMENT,
        PathSegment("1:Inner", "Inner"),
    ]


def test_build_layer_items_keys_same_named_sibling_folders_by_index(
    qgis_application,
):
    files = {"file-id": {"id": "file-id", "data_type": "vector"}}
    nodes = [
        folder_node("Foo", [layer_node("A")]),
        folder_node("Foo", [layer_node("B")]),
    ]
    folders = build_layer_items(
        make_parent(), MagicMock(), nodes, files, make_built_publication(), []
    )

    assert [folder.children()[0].parent_segments for folder in folders] == [
        [PathSegment("0:Foo", "Foo")],
        [PathSegment("1:Foo", "Foo")],
    ]


def test_double_click_without_built_publication_warns(qgis_application):
    loader = MagicMock()
    item = make_layer_item(
        loader,
        {"id": "file-id", "data_type": "vector"},
        publication=make_built_publication(loader, built_version=None),
    )

    assert item.handleDoubleClick() is True

    loader.open_publication_layers.assert_not_called()
    loader.communication.bar_warn.assert_called_once()


def test_open_multiple_publications_populates_all_then_opens_once(qgis_application):
    first = make_publication_item()
    second = make_publication_item()
    loader = MagicMock()

    with (
        patch.object(first, "populate"),
        patch.object(second, "populate"),
        patch(
            "rana_qgis_plugin.data_items.publication_items.open_publication_items"
        ) as open_items,
    ):
        open_publication_items_when_populated(loader, [first, second])
        first.setState(Qgis.BrowserItemState.Populated)
        open_items.assert_not_called()

        second.setState(Qgis.BrowserItemState.Populated)

    open_items.assert_called_once_with(loader, [first, second])


def make_refresh_item(loader, project=REFRESH_PROJECT, publication=REFRESH_PUBLICATION):
    loader.unsynced_layer_names.return_value = []
    parent = QgsDataItem(Qgis.BrowserItemType.Custom, None, "Rana", "Rana")
    item = RanaPublicationDataItem(parent, loader, project, publication, MagicMock())
    item.latest_version = 2
    return item


def add_refresh_publication_layer(
    version=1, project_data=REFRESH_PROJECT, publication_data=REFRESH_PUBLICATION
):
    project = QgsProject.instance()
    group = project.layerTreeRoot().addGroup(publication_data["name"])
    group.setCustomProperty(GROUP_PROJECT_ID_KEY, project_data["id"])
    group.setCustomProperty(GROUP_PUBLICATION_ID_KEY, publication_data["id"])
    layer = QgsVectorLayer("Point?field=value:int", "Roads", "memory")
    project.addMapLayer(layer, False)
    group.addLayer(layer)
    set_rana_refs(
        layer,
        RanaPublicationLayerRef(
            project_data["id"], publication_data["id"], "file-id", "map/roads"
        ),
    )
    stamp_publication_version(layer, version)
    return layer, group


def test_refresh_continue_removes_groups_and_layers(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    communication.custom_ask.return_value = "Continue and close"
    loader = MagicMock(communication=communication)
    item = make_refresh_item(loader)
    layer, group = add_refresh_publication_layer()
    layer_id = layer.id()

    confirm_and_refresh_stale_publications([item])

    assert layer_id not in QgsProject.instance().mapLayers()
    assert group not in QgsProject.instance().layerTreeRoot().findGroups()
    communication.custom_ask.assert_called_once()


def test_refresh_unsynced_layer_blocks_without_dialog(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    loader = MagicMock(communication=communication)
    loader.unsynced_layer_names = Loader.unsynced_layer_names
    item = make_refresh_item(loader)
    layer, _group = add_refresh_publication_layer()
    layer.setCustomProperty(STYLE_DIRTY_PROPERTY, True)

    confirm_and_refresh_stale_publications([item])

    assert layer.id() in QgsProject.instance().mapLayers()
    communication.custom_ask.assert_not_called()
    communication.bar_warn.assert_called_once()


def test_refresh_up_to_date_open_publication_is_not_rebuilt(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    loader = MagicMock(communication=communication)
    item = make_refresh_item(loader)
    add_refresh_publication_layer(version=2)

    confirm_and_refresh_stale_publications([item])

    communication.custom_ask.assert_not_called()
    communication.bar_info.assert_called_once()


def test_refresh_unsynced_up_to_date_publication_is_not_blocked(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    loader = MagicMock(communication=communication)
    loader.unsynced_layer_names = Loader.unsynced_layer_names
    item = make_refresh_item(loader)
    layer, _group = add_refresh_publication_layer(version=2)
    layer.setCustomProperty(STYLE_DIRTY_PROPERTY, True)

    confirm_and_refresh_stale_publications([item])

    communication.bar_warn.assert_not_called()
    communication.bar_info.assert_called_once()


def test_refresh_batch_close_all_applies_only_after_decisions(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    communication.custom_ask.side_effect = ["Close for all"]
    loader = MagicMock(communication=communication)
    first = make_refresh_item(loader)
    second_project = {"id": "project-2", "name": "Project 2"}
    second_publication = {"id": "publication-2", "name": "Publication 2"}
    second = make_refresh_item(loader, second_project, second_publication)
    first_layer, first_group = add_refresh_publication_layer()
    second_layer, second_group = add_refresh_publication_layer(
        project_data=second_project, publication_data=second_publication
    )
    first_layer_id = first_layer.id()
    second_layer_id = second_layer.id()

    confirm_and_refresh_stale_publications([first, second])

    assert first_layer_id not in QgsProject.instance().mapLayers()
    assert second_layer_id not in QgsProject.instance().mapLayers()
    assert first_group not in QgsProject.instance().layerTreeRoot().findGroups()
    assert second_group not in QgsProject.instance().layerTreeRoot().findGroups()
    communication.custom_ask.assert_called_once()
    assert communication.custom_ask.call_args.args[-5:] == (
        "Skip",
        "Close",
        "Close for all",
        "Skip for all",
        "Cancel",
    )


def test_refresh_batch_cancel_leaves_prior_choices_untouched(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    communication.custom_ask.side_effect = ["Close", "Cancel"]
    loader = MagicMock(communication=communication)
    first = make_refresh_item(loader)
    second_project = {"id": "project-2", "name": "Project 2"}
    second_publication = {"id": "publication-2", "name": "Publication 2"}
    second = make_refresh_item(loader, second_project, second_publication)
    first_layer, first_group = add_refresh_publication_layer()
    second_layer, second_group = add_refresh_publication_layer(
        project_data=second_project, publication_data=second_publication
    )

    confirm_and_refresh_stale_publications([first, second])

    assert first_layer.id() in QgsProject.instance().mapLayers()
    assert second_layer.id() in QgsProject.instance().mapLayers()
    assert first_group in QgsProject.instance().layerTreeRoot().findGroups()
    assert second_group in QgsProject.instance().layerTreeRoot().findGroups()


def test_refresh_batch_warns_once_for_all_blocked_publications(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    loader = MagicMock(communication=communication)
    loader.unsynced_layer_names = Loader.unsynced_layer_names
    first = make_refresh_item(loader)
    second_project = {"id": "project-2", "name": "Project 2"}
    second_publication = {"id": "publication-2", "name": "Publication 2"}
    second = make_refresh_item(loader, second_project, second_publication)
    first_layer, _ = add_refresh_publication_layer()
    second_layer, _ = add_refresh_publication_layer(
        project_data=second_project, publication_data=second_publication
    )
    first_layer.setCustomProperty(STYLE_DIRTY_PROPERTY, True)
    second_layer.setCustomProperty(STYLE_DIRTY_PROPERTY, True)

    confirm_and_refresh_stale_publications([first, second])

    communication.bar_warn.assert_called_once()
    warning = communication.bar_warn.call_args.args[0]
    assert "Publication" in warning
    assert "Publication 2" in warning
    communication.custom_ask.assert_not_called()


def make_second_refresh_item(loader):
    project = {"id": "project-2", "name": "Project 2"}
    publication = {"id": "publication-2", "name": "Publication 2"}
    item = make_refresh_item(loader, project, publication)
    layer, group = add_refresh_publication_layer(
        project_data=project, publication_data=publication
    )
    return item, layer, group


def test_refresh_single_cancel_keeps_layers(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    communication.custom_ask.return_value = "Cancel"
    loader = MagicMock(communication=communication)
    item = make_refresh_item(loader)
    layer, group = add_refresh_publication_layer()

    with patch.object(item, "refresh") as refresh:
        confirm_and_refresh_stale_publications([item])

    assert layer.id() in QgsProject.instance().mapLayers()
    assert group in QgsProject.instance().layerTreeRoot().findGroups()
    refresh.assert_not_called()


def test_refresh_batch_skip_closes_only_the_other_publication(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    communication.custom_ask.side_effect = ["Skip", "Close"]
    loader = MagicMock(communication=communication)
    first = make_refresh_item(loader)
    first_layer, _ = add_refresh_publication_layer()
    second, second_layer, _ = make_second_refresh_item(loader)
    second_layer_id = second_layer.id()

    confirm_and_refresh_stale_publications([first, second])

    assert first_layer.id() in QgsProject.instance().mapLayers()
    assert second_layer_id not in QgsProject.instance().mapLayers()


def test_refresh_batch_skip_for_all_keeps_earlier_close(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    communication.custom_ask.side_effect = ["Close", "Skip for all"]
    loader = MagicMock(communication=communication)
    first = make_refresh_item(loader)
    first_layer, _ = add_refresh_publication_layer()
    first_layer_id = first_layer.id()
    second, second_layer, _ = make_second_refresh_item(loader)
    third_project = {"id": "project-3", "name": "Project 3"}
    third_publication = {"id": "publication-3", "name": "Publication 3"}
    third = make_refresh_item(loader, third_project, third_publication)
    third_layer, _ = add_refresh_publication_layer(
        project_data=third_project, publication_data=third_publication
    )

    confirm_and_refresh_stale_publications([first, second, third])

    assert communication.custom_ask.call_count == 2
    assert first_layer_id not in QgsProject.instance().mapLayers()
    assert second_layer.id() in QgsProject.instance().mapLayers()
    assert third_layer.id() in QgsProject.instance().mapLayers()


def test_refresh_batch_cancel_still_rebuilds_unopened_publications(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    communication.custom_ask.return_value = "Cancel"
    loader = MagicMock(communication=communication)
    opened = make_refresh_item(loader)
    add_refresh_publication_layer()
    second, _, _ = make_second_refresh_item(loader)
    unopened = make_refresh_item(
        loader, {"id": "project-3"}, {"id": "publication-3", "name": "Unopened"}
    )

    with (
        patch.object(unopened, "depopulate") as depopulate,
        patch.object(unopened, "refresh") as refresh,
    ):
        confirm_and_refresh_stale_publications([opened, second, unopened])

    depopulate.assert_called_once()
    refresh.assert_called_once()


def test_refresh_scoped_leaves_unopened_publications_alone(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    loader = MagicMock(communication=communication)
    item = make_refresh_item(loader)

    with (
        patch.object(item, "depopulate") as depopulate,
        patch.object(item, "refresh") as refresh,
    ):
        confirm_and_refresh_stale_publications([item], scoped=True)

    depopulate.assert_not_called()
    refresh.assert_not_called()
    communication.bar_info.assert_not_called()


def test_refresh_ignores_unstamped_publication_layers(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    loader = MagicMock(communication=communication)
    item = make_refresh_item(loader)
    layer, _ = add_refresh_publication_layer()
    layer.removeCustomProperty(PUBLICATION_VERSION_KEY)

    with patch.object(item, "refresh") as refresh:
        confirm_and_refresh_stale_publications([item])

    communication.custom_ask.assert_not_called()
    refresh.assert_called_once()
    assert layer.id() in QgsProject.instance().mapLayers()


def test_refresh_continue_removes_emptied_project_groups(qgis_application):
    QgsProject.instance().clear()
    communication = MagicMock()
    communication.custom_ask.return_value = "Continue and close"
    loader = MagicMock(communication=communication)
    item = make_refresh_item(loader)
    root = QgsProject.instance().layerTreeRoot()
    project_group = root.addGroup("Project")
    project_group.setCustomProperty(GROUP_PROJECT_ID_KEY, REFRESH_PROJECT["id"])
    publication_group = project_group.addGroup("Publication")
    publication_group.setCustomProperty(GROUP_PROJECT_ID_KEY, REFRESH_PROJECT["id"])
    publication_group.setCustomProperty(
        GROUP_PUBLICATION_ID_KEY, REFRESH_PUBLICATION["id"]
    )
    layer = QgsVectorLayer("Point", "Roads", "memory")
    QgsProject.instance().addMapLayer(layer, False)
    publication_group.addLayer(layer)
    set_rana_refs(
        layer,
        RanaPublicationLayerRef(
            REFRESH_PROJECT["id"], REFRESH_PUBLICATION["id"], "file-id", "map/roads"
        ),
    )
    stamp_publication_version(layer, 1)
    layer_id = layer.id()

    confirm_and_refresh_stale_publications([item])

    assert layer_id not in QgsProject.instance().mapLayers()
    assert root.children() == []
