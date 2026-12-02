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


def test_general_info_missing_description():
    publication = {k: v for k, v in PUBLICATION.items() if k != "description"}
    info = PublicationInfoModel(publication, None, {}).get_general_info()

    assert info.description.value is None
    assert info.description.error is True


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
