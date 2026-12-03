import pytest

from rana_qgis_plugin.widgets.publication_info_models import PublicationInfoModel

CREATOR = {"given_name": "Ada", "family_name": "Lovelace", "id": "u1"}
PUBLICATION = {
    "name": "Flood maps",
    "created_at": "2026-01-15T10:00:00+00:00",
    "updated_at": "2026-02-20T12:30:00+00:00",
    "description": "Maps for the **flood** study",
    "creator": CREATOR,
}


def test_general_info_complete():
    info = PublicationInfoModel(PUBLICATION, None, {}).get_general_info()

    assert info.name.value == "Flood maps"
    assert info.name.error is False
    assert info.description.value == "Maps for the **flood** study"
    assert info.description.error is False
    assert info.creator.value == "Ada Lovelace"
    assert info.creator.error is False
    assert info.avatar_user == CREATOR
    assert info.created.error is False
    assert info.created.value
    assert info.updated.error is False
    assert info.updated.value


@pytest.mark.parametrize(
    "publication",
    [
        {k: v for k, v in PUBLICATION.items() if k != "description"},
        {**PUBLICATION, "description": ""},
    ],
    ids=["missing", "empty"],
)
def test_general_info_without_description_shows_no_description(publication):
    info = PublicationInfoModel(publication, None, {}).get_general_info()

    assert info.description.value == "No description"
    assert info.description.error is False


def test_general_info_missing_creator():
    publication = {k: v for k, v in PUBLICATION.items() if k != "creator"}
    info = PublicationInfoModel(publication, None, {}).get_general_info()

    assert info.creator.value is None
    assert info.creator.error is True
    assert info.avatar_user is None


def test_general_info_missing_updated():
    publication = {k: v for k, v in PUBLICATION.items() if k != "updated_at"}
    info = PublicationInfoModel(publication, None, {}).get_general_info()

    assert info.updated.value is None
    assert info.updated.error is True
    assert info.created.error is False


def test_map_tree_contains_nested_maps_folders_and_layer_types():
    version = {
        "maps": [
            {
                "name": "Overview",
                "layers": [
                    {"name": "Base", "type": "layer", "file_path": "f1"},
                    {
                        "name": "Analysis",
                        "type": "folder",
                        "layers": [
                            {
                                "name": "Results",
                                "type": "layer",
                                "file_path": "f2",
                            }
                        ],
                    },
                ],
            }
        ]
    }
    files = {
        "f1": {"data_type": "geopackage"},
        "f2": {"data_type": "raster"},
    }

    tree = PublicationInfoModel(PUBLICATION, version, files).get_map_tree()

    assert [(node.name, node.kind) for node in tree] == [("Overview", "map")]
    assert [(node.name, node.kind) for node in tree[0].children] == [
        ("Base", "layer"),
        ("Analysis", "folder"),
    ]
    assert tree[0].children[0].data_type == "geopackage"
    result = tree[0].children[1].children[0]
    assert result.name == "Results"
    assert result.data_type == "raster"


def test_map_tree_marks_layer_with_missing_file():
    version = {
        "maps": [
            {
                "name": "Overview",
                "layers": [
                    {"name": "Missing", "type": "layer", "file_path": "unknown"}
                ],
            }
        ]
    }

    layer = PublicationInfoModel(PUBLICATION, version, {}).get_map_tree()[0].children[0]

    assert layer.file_missing is True
    assert layer.data_type is None


def test_map_tree_is_empty_without_version_or_when_maps_failed():
    assert PublicationInfoModel(PUBLICATION, None, {}).get_map_tree() == []
    assert (
        PublicationInfoModel(PUBLICATION, {"maps": []}, {}, True).get_map_tree() == []
    )
