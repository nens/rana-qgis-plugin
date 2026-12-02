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


@dataclass
class MapNode:
    """One map, folder, or layer in a publication map tree."""

    name: str
    kind: str
    data_type: str | None = None
    children: list["MapNode"] | None = None
    file_missing: bool = False


class PublicationInfoModel:
    """Presentation data for a published version of a publication."""

    def __init__(
        self,
        publication: dict | None,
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

    def get_map_tree(self) -> list[MapNode]:
        """Build the nested map, folder, and layer tree for the version."""
        if self.version is None or self.maps_failed:
            return []

        return [
            MapNode(
                name=map_data["name"],
                kind="map",
                children=self._get_layer_nodes(map_data.get("layers", [])),
            )
            for map_data in self.version.get("maps", [])
        ]

    def _get_layer_nodes(self, layers: list[dict]) -> list[MapNode]:
        nodes = []
        for layer in layers:
            kind = layer.get("type")
            if kind == "folder":
                nodes.append(
                    MapNode(
                        name=layer["name"],
                        kind=kind,
                        children=self._get_layer_nodes(layer.get("layers", [])),
                    )
                )
            elif kind == "layer":
                file = self.files_by_id.get(layer.get("file_path"))
                nodes.append(
                    MapNode(
                        name=layer["name"],
                        kind=kind,
                        data_type=file.get("data_type") if file else None,
                        file_missing=file is None,
                    )
                )
        return nodes
