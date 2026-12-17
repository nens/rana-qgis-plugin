import copy

import pytest

import rana_qgis_plugin.utils.publication_version as publication_version

VERSION_PAYLOAD = {
    "version": 3,
    "maps": [
        {
            "name": "Map",
            "layers": [
                {
                    "name": "Folder",
                    "type": "folder",
                    "layers": [
                        {
                            "name": "Same",
                            "type": "layer",
                            "style_id": "old-top",
                            "min_max": [0, 10],
                            "properties": None,
                        },
                        {
                            "name": "Same",
                            "type": "layer",
                            "style_id": "old-top",
                            "min_max": [0, 5],
                            "properties": {"style_id": "old", "min_max": [1, 2]},
                        },
                    ],
                },
                {
                    "name": "Top",
                    "type": "layer",
                    "style_id": "old-top",
                    "min_max": [0, 1],
                },
            ],
        },
        {
            "name": "Other",
            "layers": [
                {
                    "name": "Same",
                    "type": "layer",
                    "style_id": "old-top",
                    "min_max": [0, 2],
                }
            ],
        },
    ],
}


def iter_layer_nodes(nodes):
    for node in nodes:
        if node.get("type") == "layer":
            yield node
        yield from iter_layer_nodes(node.get("layers") or [])


def test_with_style_ids_resolves_nodes_by_index():
    payload = publication_version.copy_publication_version_with_style_ids(
        VERSION_PAYLOAD,
        {
            "0:Map/0:Folder/0:Same": "first",
            "0:Map/0:Folder/1:Same": "second",
            "0:Map/1:Top": "top",
            "1:Other/0:Same": "other",
        },
        4,
    )

    assert payload["version"] == 4
    assert (
        payload["maps"][0]["layers"][0]["layers"][0]["properties"]["style_id"]
        == "first"
    )
    assert (
        payload["maps"][0]["layers"][0]["layers"][1]["properties"]["style_id"]
        == "second"
    )
    assert payload["maps"][0]["layers"][1]["properties"]["style_id"] == "top"
    assert payload["maps"][1]["layers"][0]["properties"]["style_id"] == "other"


def test_with_style_ids_sets_only_addressed_siblings():
    payload = publication_version.copy_publication_version_with_style_ids(
        VERSION_PAYLOAD, {"0:Map/0:Folder/1:Same": "sid"}, 4
    )

    folder_layers = payload["maps"][0]["layers"][0]["layers"]
    assert folder_layers[0]["properties"] is None
    assert folder_layers[1]["properties"] == {"style_id": "sid", "min_max": [1, 2]}


def test_with_style_ids_creates_properties_when_none():
    base = VERSION_PAYLOAD
    payload = publication_version.copy_publication_version_with_style_ids(
        base, {"0:Map/1:Top": "sid"}, 4
    )

    assert payload["maps"][0]["layers"][1]["properties"] == {"style_id": "sid"}
    assert "properties" not in base["maps"][0]["layers"][1]


@pytest.mark.parametrize(
    "node_path",
    [
        "0:Map/0:Folder/2:Same",  # index out of range
        "0:Map/0:Folder/0:Wrong",  # name mismatch
        "1:Map/0:Folder",  # wrong map index for the name
        "5:Missing",  # unknown map
        "0:Map/1:Top/0:Child",  # descends into a layer without children
        "Map/Top",  # keys without index
        "",
    ],
)
def test_with_style_ids_raises_for_unknown_paths(node_path):
    with pytest.raises(ValueError, match="not found"):
        publication_version.copy_publication_version_with_style_ids(
            VERSION_PAYLOAD, {node_path: "sid"}, 4
        )


def test_with_style_ids_does_not_modify_base():
    base = VERSION_PAYLOAD
    expected = copy.deepcopy(base)

    payload = publication_version.copy_publication_version_with_style_ids(
        base, {"0:Map/1:Top": "sid"}, 4
    )

    assert base == expected
    assert payload is not base
    assert payload["maps"][0] is not base["maps"][0]


def test_with_style_ids_sets_new_properties_style_id_on_synced_layer():
    payload = publication_version.copy_publication_version_with_style_ids(
        VERSION_PAYLOAD, {"0:Map/0:Folder/1:Same": "new"}, 4
    )

    synced = payload["maps"][0]["layers"][0]["layers"][1]
    assert synced["properties"] == {"style_id": "new", "min_max": [1, 2]}


def test_with_style_ids_drops_deprecated_top_level_fields_on_all_layers():
    payload = publication_version.copy_publication_version_with_style_ids(
        VERSION_PAYLOAD, {"0:Map/0:Folder/1:Same": "new"}, 4
    )

    layers = list(iter_layer_nodes(payload["maps"]))
    assert len(layers) == 4
    for layer in layers:
        assert "style_id" not in layer
        assert "min_max" not in layer


def test_with_style_ids_keeps_properties_min_max():
    payload = publication_version.copy_publication_version_with_style_ids(
        VERSION_PAYLOAD, {"0:Map/0:Folder/1:Same": "new"}, 4
    )

    assert payload["maps"][0]["layers"][0]["layers"][1]["properties"]["min_max"] == [
        1,
        2,
    ]


def test_with_style_ids_drops_deprecated_fields_from_base_copy_only():
    base = copy.deepcopy(VERSION_PAYLOAD)

    publication_version.copy_publication_version_with_style_ids(
        base, {"0:Map/1:Top": "sid"}, 4
    )

    assert base == VERSION_PAYLOAD
    assert base["maps"][1]["layers"][0]["style_id"] == "old-top"
