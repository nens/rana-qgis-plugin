"""Presentation models for the Rana publication information dialog."""

from dataclasses import dataclass

from rana_qgis_plugin.widgets.info_models import (
    FieldValue,
    parse_timestamp,
    parse_username,
)


@dataclass
class PublicationGeneralInfo:
    """Data rendered by the publication General box."""

    name: FieldValue
    created: FieldValue
    description: FieldValue
    creator: FieldValue
    avatar_user: dict | None
    updated: FieldValue


class PublicationInfoModel:
    """Presentation data for a published version of a publication."""

    def __init__(
        self,
        publication: dict,
        version: dict | None,
        files_by_id: dict,
        maps_failed: bool = False,
    ):
        self.publication = publication or {}
        self.version = version
        self.files_by_id = files_by_id
        self.maps_failed = maps_failed

    def get_general_info(self) -> PublicationGeneralInfo:
        """Build the General box data for the publication."""
        description = FieldValue.from_dict(self.publication, "description")
        if not description.value:
            description = FieldValue(None, True, "Missing description")
        creator = self.publication.get("creator")
        return PublicationGeneralInfo(
            name=FieldValue.from_dict(self.publication, "name"),
            created=parse_timestamp(self.publication.get("created_at")),
            description=description,
            creator=parse_username(creator),
            avatar_user=creator,
            updated=parse_timestamp(self.publication.get("updated_at")),
        )
