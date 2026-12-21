from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Optional, cast

if TYPE_CHECKING:
    from rana_qgis_plugin.layer_management.layer_manager import RanaFileLayerRef
    from rana_qgis_plugin.workers.style_layers import LayerSource


@dataclass(frozen=True)
class UploadableLayerItem:
    """A linked Rana file and its local source path."""

    rana_ref: "RanaFileLayerRef"
    local_file_path: Path
    layer_name: str
    project_name: str


class DataType(Enum):
    raster = "raster"
    vector = "vector"
    schematisation = "threedi-schematisation"
    scenario = "scenario"

    @classmethod
    def from_value(cls, value: str) -> Optional["DataType"]:
        if value in cls._value2member_map_:
            return cast("DataType", cls._value2member_map_[value])
        return None


@dataclass(frozen=True)
class PublicationStyleTarget:
    """The publication version and node that a publication style upload targets."""

    publication_id: str
    opened_version: int
    node_path: str


@dataclass
class PublicationSyncContext:
    """State of one publication's style sync, carried by its upload task."""

    project_id: str
    publication_id: str
    opened_version: int
    target_version: int
    base: dict
    node_paths: list[str]


@dataclass(frozen=True)
class StyleUploadItem:
    """Inputs for one style upload operation."""

    data_type: DataType
    local_file_path: str
    file_ref_str: str
    upload_func: Callable[[list], object]
    layer_in_file: str | None = None
    project_id: str | None = None
    descriptor_id: str | None = None
    file_id: str | None = None
    layer_source: Optional["LayerSource"] = None
    publication: Optional[PublicationStyleTarget] = None
    # Ids of the layers whose styles this item uploads; only these are cleared.
    layer_ids: frozenset[str] = frozenset()


class PublicationOpenKind(Enum):
    VECTOR_LAYER = "vector_layer"
    RASTER = "raster"
    SCENARIO_WMS = "scenario_wms"


@dataclass(frozen=True)
class PathSegment:
    """One step in a layer-tree path.

    ``key`` identifies the group among its siblings and is stored as the
    group's ``rana/path_segment``; ``name`` is what the layer panel shows.
    Publication maps, folders and layers can share a name with a sibling, so
    their key holds the position as well (``<index>:<name>``).
    """

    key: str
    name: str

    @classmethod
    def from_name(cls, name: str) -> "PathSegment":
        """Create a segment whose name is unique among its siblings."""
        return cls(name, name)


@dataclass
class RanaFileData:
    file: dict
    data_type: DataType


@dataclass(kw_only=True)
class RanaPublicationFileData(RanaFileData):
    parent_segments: list[PathSegment]  # map and folders above the layer
    layer_segment: PathSegment  # the layer itself, last part of its node path
    display_name: str  # name for layer in Qgis layer panel
    style_id: Optional[str] = None
    layer_in_file: Optional[str] = None


@dataclass
class LocalPublicationFileData(RanaPublicationFileData):
    local_path: str

    @staticmethod
    def from_file_data(
        local_path: str, file_data: RanaPublicationFileData
    ) -> "LocalPublicationFileData":
        return LocalPublicationFileData(local_path=local_path, **file_data.__dict__)


@dataclass(frozen=True)
class OpenFileRequest:
    """Request to open all layers from a Rana file."""

    project: dict
    file_item: dict


@dataclass(frozen=True)
class OpenPublicationLayerRequest:
    """Request to open one layer of a publication version.

    ``open_kind`` comes from ``publication_open_kind``; None means the layer
    cannot be opened and the loader reports it as unsupported.
    """

    project: dict
    publication: dict
    publication_version: dict
    file_data: RanaPublicationFileData
    open_kind: PublicationOpenKind | None


@dataclass(frozen=True)
class OpenSchematisationRequest:
    """Request to open a Rana schematisation."""

    project: dict
    file_item: dict
    revision_id: int | None = None


@dataclass(frozen=True)
class OpenScenarioRequest:
    """Request to download and open the results of a Rana scenario."""

    project: dict
    file_item: dict


@dataclass(frozen=True)
class OpenScenarioWmsRequest:
    """Request to open the WMS layers of a Rana scenario."""

    project: dict
    file_item: dict


@dataclass(frozen=True)
class VectorLayerRef:
    """Identify one spatial layer in a Rana vector file."""

    name: str
    id: str


@dataclass(frozen=True)
class VectorTableRef:
    """Identify one geometryless table in a Rana vector file."""

    name: str
    id: str


@dataclass(frozen=True)
class OpenVectorFileRequest:
    """Request to open selected layers and tables from one vector file."""

    project: dict
    file_item: dict
    children: tuple[VectorLayerRef | VectorTableRef, ...]


@dataclass(frozen=True)
class OpenFolderRequest:
    """Request to open all openable files under a Rana folder."""

    project: dict
    folder_path: str
