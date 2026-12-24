import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, Optional, TypeVar, cast

from qgis.core import (
    QgsDataSourceUri,
    QgsLayerTreeGroup,
    QgsLayerTreeLayer,
    QgsLayerTreeNode,
    QgsMapLayer,
    QgsProject,
    QgsRasterLayer,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QSettings

from rana_qgis_plugin.auth import get_authcfg_id
from rana_qgis_plugin.layer_management.layer_dirty_flags import (
    DATA_FINGERPRINT_PROPERTY,
    attach_dirty_tracking,
    attach_style_dirty_tracking,
    clear_data_sync_state,
)
from rana_qgis_plugin.simulation.utils import (
    BuildOptionActions,
    load_local_schematisation,
)
from rana_qgis_plugin.utils.data_models import PathSegment, RanaPublicationFileData
from rana_qgis_plugin.utils.qgis import (
    get_qml_name_for_layer,
    get_qml_path_for_raster,
    get_threedi_results_analysis_tool_instance,
    strip_rana_properties_from_qml,
)

if TYPE_CHECKING:
    from threedi_mi_utils import LocalSchematisation

    from rana_qgis_plugin.communication import UICommunication


GROUP_PROJECT_ID_KEY = "rana/project_id"
GROUP_PATH_SEGMENT_KEY = "rana/path_segment"
GROUP_SCHEMATISATION_ID_KEY = "rana/schematisation_id"
GROUP_REVISION_NUMBER_KEY = "rana/revision_number"
GROUP_PUBLICATION_ID_KEY = "rana/publication_id"
PUBLICATION_VERSION_KEY = "rana/publication_version"
PUBLICATION_SHARED_DEPTH = 2
ORDER_KEY_PROPERTY = "rana/order_key"
# Property the schematisation editor stores on its group; see its
# SCHEMATISATION_GPKG_PATH_KEY.
SCHEMATISATION_EDITOR_GPKG_PATH_KEY = "threedi_schematisation_editor/model_gpkg_path"
RANA_REF_KIND_KEY = "rana/ref_kind"


_RanaLayerRefT = TypeVar("_RanaLayerRefT", bound="RanaLayerRef")


@dataclass(frozen=True)
class RanaLayerRef:
    """Shared base for Rana references stored in a map layer's custom properties.

    Subclasses set a unique ``KIND`` (stored under ``rana/ref_kind``), map each
    field to a ``rana/`` property key in ``PROPERTY_KEYS`` and list the fields
    that must be present in ``REQUIRED_FIELDS``. Optional fields read back as
    None when missing or empty.
    """

    KIND: ClassVar[str] = ""
    PROPERTY_KEYS: ClassVar[dict[str, str]] = {}
    REQUIRED_FIELDS: ClassVar[tuple[str, ...]] = ()

    def apply_to(self, layer: QgsMapLayer) -> None:
        """Store this reference in the layer's Rana custom properties."""
        layer.setCustomProperty(RANA_REF_KIND_KEY, self.KIND)
        for field, property_key in self.PROPERTY_KEYS.items():
            layer.setCustomProperty(property_key, getattr(self, field))

    @classmethod
    def from_layer(
        cls: type[_RanaLayerRefT], layer: QgsMapLayer
    ) -> Optional[_RanaLayerRefT]:
        """Create a reference of this class from a layer's custom properties.

        Called on RanaLayerRef, dispatches by the stored reference kind. Called
        on a subclass, returns None unless the stored kind matches that subclass.
        """
        if cls is RanaLayerRef:
            kind = layer.customProperty(RANA_REF_KIND_KEY)
            ref_class: type[RanaFileLayerRef] | type[RanaPublicationLayerRef] | None
            ref_class = {
                RanaFileLayerRef.KIND: RanaFileLayerRef,
                RanaPublicationLayerRef.KIND: RanaPublicationLayerRef,
            }.get(kind)
            if ref_class is None:
                return None
            return cast(_RanaLayerRefT, ref_class.from_layer(layer))
        if layer.customProperty(RANA_REF_KIND_KEY) != cls.KIND:
            return None
        kwargs: dict[str, Optional[str]] = {}
        for field, property_key in cls.PROPERTY_KEYS.items():
            value = layer.customProperty(property_key)
            if field in cls.REQUIRED_FIELDS:
                if not isinstance(value, str):
                    return None
                kwargs[field] = value
            else:
                kwargs[field] = value if isinstance(value, str) and value else None
        return cls(**kwargs)


@dataclass(frozen=True)
class RanaFileLayerRef(RanaLayerRef):
    """Identify the Rana file resource represented by a map layer."""

    project_id: str
    file_id: str
    descriptor_id: Optional[str] = None
    layer_id: Optional[str] = None
    # Optional: layers linked before the name was stored have none.
    project_name: Optional[str] = None
    # Optional: the file ref the local copy was last synced to.
    file_ref: Optional[str] = None

    KIND: ClassVar[str] = "file"
    PROPERTY_KEYS: ClassVar[dict[str, str]] = {
        "project_id": "rana/project_id",
        "file_id": "rana/file_id",
        "descriptor_id": "rana/descriptor_id",
        "layer_id": "rana/layer_id",
        "project_name": "rana/project_name",
        "file_ref": "rana/file_ref",
    }
    REQUIRED_FIELDS: ClassVar[tuple[str, ...]] = ("project_id", "file_id")


@dataclass(frozen=True)
class RanaPublicationLayerRef(RanaLayerRef):
    """Identify the publication item a read-only publication layer came from."""

    project_id: str
    publication_id: str
    file_id: str
    node_path: str
    descriptor_id: Optional[str] = None
    layer_in_file: Optional[str] = None
    project_name: Optional[str] = None

    KIND: ClassVar[str] = "publication"
    PROPERTY_KEYS: ClassVar[dict[str, str]] = {
        "project_id": "rana/project_id",
        "publication_id": "rana/publication_id",
        "node_path": "rana/publication_node_path",
        "file_id": "rana/file_id",
        "descriptor_id": "rana/descriptor_id",
        "layer_in_file": "rana/layer_in_file",
        "project_name": "rana/project_name",
    }
    REQUIRED_FIELDS: ClassVar[tuple[str, ...]] = (
        "project_id",
        "publication_id",
        "file_id",
        "node_path",
    )


def set_rana_refs(layer: QgsMapLayer, rana_refs: RanaLayerRef) -> None:
    """Store a Rana reference in a map layer."""
    rana_refs.apply_to(layer)


def clear_rana_file_ref(layer: QgsMapLayer) -> None:
    """Remove the stored Rana file reference and its sync state from a map layer."""
    layer.removeCustomProperty(RANA_REF_KIND_KEY)
    for property_key in RanaFileLayerRef.PROPERTY_KEYS.values():
        layer.removeCustomProperty(property_key)
    layer.removeCustomProperty(DATA_FINGERPRINT_PROPERTY)
    clear_data_sync_state(layer)


def is_rana_file_linked(layer: QgsMapLayer) -> bool:
    """Return whether a map layer has a complete Rana file reference."""
    return RanaFileLayerRef.from_layer(layer) is not None


def is_rana_publication_linked(layer: QgsMapLayer) -> bool:
    """Return whether a map layer has a complete Rana publication reference."""
    return RanaPublicationLayerRef.from_layer(layer) is not None


def find_rana_file_layers(project_id: str, file_id: str) -> list[QgsMapLayer]:
    """Return every project layer linked to a Rana file, in layer tree order.

    A file's style covers all its layers, also those moved out of the file's
    group or opened in a second group.
    """
    project = QgsProject.instance()
    root = project.layerTreeRoot() if project is not None else None
    if root is None:
        return []
    layers: list[QgsMapLayer] = []
    for node in root.findLayers():
        layer = node.layer()
        if layer is None:
            continue
        ref = RanaFileLayerRef.from_layer(layer)
        if ref is not None and (ref.project_id, ref.file_id) == (project_id, file_id):
            layers.append(layer)
    return layers


def publication_order_key(segment: PathSegment) -> tuple[int, str]:
    """Return the sibling order key for a publication map, folder or layer segment."""
    index, sep, name = segment.key.partition(":")
    if sep and index.isdigit():
        return int(index), name.lower()
    return 0, segment.name.lower()


def order_key_insert_index(
    sibling_keys: list[tuple[int, str] | None], key: tuple[int, str]
) -> int:
    """Return the index before the first keyed sibling greater than ``key``."""
    for index, sibling_key in enumerate(sibling_keys):
        if sibling_key is not None and sibling_key > key:
            return index
    return len(sibling_keys)


def set_order_key(node: QgsLayerTreeNode | QgsMapLayer, key: tuple[int, str]) -> None:
    node.setCustomProperty(ORDER_KEY_PROPERTY, json.dumps(list(key)))


def get_order_key(node: QgsLayerTreeNode | QgsMapLayer) -> tuple[int, str] | None:
    """Return the stored order key, or None when absent or malformed."""
    raw = node.customProperty(ORDER_KEY_PROPERTY)
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    # The property may hold any JSON shape, so check the container type, then the
    # length, then each element type: a non-list, a wrong-length list, and a
    # length-2 list with wrong element types (e.g. [1.5, "a"]) each need a separate check.
    if (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[0], int)
        and isinstance(value[1], str)
    ):
        return value[0], value[1]
    return None


def node_order_key(node: QgsLayerTreeNode) -> tuple[int, str] | None:
    """Return the order key of a layer tree child, whether it is a layer or a group.

    A layer's key is stored on its map layer, which keeps it across tree moves and
    project save/load; a group's key is stored on the group node itself.
    """
    if isinstance(node, QgsLayerTreeLayer):
        layer = node.layer()
        return get_order_key(layer) if layer is not None else None
    return get_order_key(node)


def find_or_create_group(
    parent: QgsLayerTreeGroup,
    segment: PathSegment,
    identity_metadata: dict[str, str],
    order_key: tuple[int, str] | None,
) -> QgsLayerTreeGroup:
    """Find or create one child group matching ``segment`` and ``identity_metadata``.

    Each segment is matched by its key, stored as the ``rana/path_segment``
    property, and every key/value pair in ``identity_metadata``. A group
    created for this segment is shown with the segment's name and receives
    both the path property and identity metadata. A group without a
    ``rana/path_segment`` property (predating this tagging, or user-created)
    still matches by name and identity, so it is adopted instead of
    duplicated.

    When ``order_key`` is given, a newly created group is inserted before the
    first keyed sibling with a greater key, else appended; it then receives
    the key itself. An adopted or already-matching group is never moved or
    re-keyed. ``order_key`` is ignored (plain append) when ``None``.
    """
    match = None
    untagged_match = None
    for child in parent.children():
        if not isinstance(child, QgsLayerTreeGroup):
            continue
        child_segment = child.customProperty(GROUP_PATH_SEGMENT_KEY)
        if child_segment is None:
            if child.name() == segment.name and all(
                child.customProperty(key) in (None, value)
                for key, value in identity_metadata.items()
            ):
                untagged_match = child
            continue
        if child_segment != segment.key:
            continue
        if all(
            child.customProperty(key) == value
            for key, value in identity_metadata.items()
        ):
            match = child
            break
    if match is None:
        if untagged_match is not None:
            match = untagged_match
        elif order_key is None:
            match = parent.addGroup(segment.name)
        else:
            index = order_key_insert_index(
                [node_order_key(child) for child in parent.children()], order_key
            )
            match = parent.insertGroup(index, segment.name)
            assert match is not None
            set_order_key(match, order_key)
        assert match is not None
        match.setCustomProperty(GROUP_PATH_SEGMENT_KEY, segment.key)
        for key, value in identity_metadata.items():
            match.setCustomProperty(key, value)
    return match


def find_or_create_rana_file_group(
    parents: list[str], project_id: str, leaf_is_file: bool = True
) -> QgsLayerTreeGroup:
    """Walk *parents* names, creating Rana file groups as needed.

    File paths are unique within a folder, so each name is also the key.
    Folders sort before files; the leaf segment is ranked as a file when
    ``leaf_is_file`` is true.
    """
    project = QgsProject.instance()
    assert project is not None
    root = project.layerTreeRoot()
    assert root is not None
    group: QgsLayerTreeGroup = root
    identity = {GROUP_PROJECT_ID_KEY: project_id}
    last = len(parents) - 1
    for index, name in enumerate(parents):
        if index == 1 and name == "files":
            key = (0, "files")
        elif index == last and leaf_is_file and index > 1:
            key = (1, name.lower())
        else:
            key = (0, name.lower())
        group = find_or_create_group(group, PathSegment.from_name(name), identity, key)
    return group


def collect_open_file_layers(
    root: QgsLayerTreeGroup, project_id: str, file_id: str
) -> list[QgsMapLayer]:
    """Return open layers for one Rana project file."""
    layers = []
    for node in root.findLayers():
        layer = node.layer()
        if layer is None:
            continue
        ref = RanaFileLayerRef.from_layer(layer)
        if ref is not None and ref.project_id == project_id and ref.file_id == file_id:
            layers.append(layer)
    return layers


def find_or_create_publication_groups(
    parents: list[PathSegment],
    project_id: str,
    publication_id: str,
    publication_version: int | str,
) -> QgsLayerTreeGroup:
    """Walk the publication tree, reusing groups with matching metadata.

    The project and ``publications`` groups are shared by every publication
    of the project, so they are identified by ``project_id`` alone. The groups
    below them are identified by ``publication_id`` as well. Maps, folders and
    layers are ordered by their manifest index; the project, ``publications``
    and publication segments are ordered by name/canonical rank.

    Args:
        parents: Complete path: project group, ``publications``, then the
            publication's own groups.
        project_id: Rana project owning the publication.
        publication_id: Publication identifying the groups below the shared root.
        publication_version: Version stamp written on the publication group
            each time the path is opened.

    Returns:
        The final group in the publication path.
    """
    project = QgsProject.instance()
    assert project is not None
    root = project.layerTreeRoot()
    assert root is not None
    group: QgsLayerTreeGroup = root
    shared_identity = {GROUP_PROJECT_ID_KEY: project_id}
    publication_identity = {
        **shared_identity,
        GROUP_PUBLICATION_ID_KEY: publication_id,
    }
    for index, segment in enumerate(parents):
        identity = (
            shared_identity
            if index < PUBLICATION_SHARED_DEPTH
            else publication_identity
        )
        if index == 1:
            key = (1, "publications")
        elif index in (0, 2):
            key = (0, segment.name.lower())
        else:
            key = publication_order_key(segment)
        group = find_or_create_group(group, segment, identity, key)
        if index == PUBLICATION_SHARED_DEPTH:
            group.setCustomProperty(PUBLICATION_VERSION_KEY, publication_version)
    return group


def publication_layer_path_and_ref(
    project: dict, publication: dict, file_data: RanaPublicationFileData
) -> tuple[list[PathSegment], RanaPublicationLayerRef]:
    """Return the layer-tree path and Rana reference for a publication layer.

    The path runs from the project group through ``publications`` and the
    publication to the layer's map and folders. The reference's node path
    uses the segment keys, so same-named siblings stay distinct.
    """
    parents = [
        PathSegment.from_name(project["name"]),
        PathSegment.from_name("publications"),
        PathSegment.from_name(publication["name"]),
        *file_data.parent_segments,
    ]
    file_item = file_data.file
    ref = RanaPublicationLayerRef(
        project_id=project["id"],
        publication_id=publication["id"],
        file_id=file_item["id"],
        node_path="/".join(
            segment.key
            for segment in [*file_data.parent_segments, file_data.layer_segment]
        ),
        descriptor_id=file_item.get("descriptor_id"),
        layer_in_file=file_data.layer_in_file,
        project_name=project["name"],
    )
    return parents, ref


def opened_publication_version(layer: QgsMapLayer) -> Optional[int]:
    """Return the publication version stored on *layer*.

    Returns None when the layer has no ``rana/publication_version`` property or
    the stored value is not an integer.
    """
    value = layer.customProperty(PUBLICATION_VERSION_KEY)
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def stamp_publication_version(
    layer: QgsMapLayer, publication_version: int | str
) -> None:
    """Store the publication version directly on a publication layer."""
    layer.setCustomProperty(PUBLICATION_VERSION_KEY, publication_version)


def find_publication_root_groups(
    project_id: str, publication_id: str
) -> list[QgsLayerTreeGroup]:
    """Return the publication-root groups identified by stable metadata.

    A publication root carries ``project_id`` and ``publication_id`` and its
    parent does not carry the same ``publication_id``. Display names are not
    used, so renamed or moved groups are still found.
    """
    project = QgsProject.instance()
    assert project is not None
    root = project.layerTreeRoot()
    assert root is not None
    roots = []
    for group in root.findGroups(recursive=True):
        if (
            group.customProperty(GROUP_PROJECT_ID_KEY) != project_id
            or group.customProperty(GROUP_PUBLICATION_ID_KEY) != publication_id
        ):
            continue
        parent = group.parent()
        if (
            isinstance(parent, QgsLayerTreeGroup)
            and parent.customProperty(GROUP_PUBLICATION_ID_KEY) == publication_id
        ):
            continue
        roots.append(group)
    return roots


def find_publication_layers(project_id: str, publication_id: str) -> list[QgsMapLayer]:
    """Return every project layer linked to a publication.

    Layers are matched on their publication reference, wherever they sit in
    the layer tree, so layers moved out of the publication group are included.
    """
    project = QgsProject.instance()
    assert project is not None
    layers: list[QgsMapLayer] = []
    for layer in project.mapLayers().values():
        ref = RanaPublicationLayerRef.from_layer(layer)
        if (
            ref is not None
            and ref.project_id == project_id
            and ref.publication_id == publication_id
        ):
            layers.append(layer)
    return layers


def find_opened_publication_layers(
    project_id: str, publication_id: str
) -> list[QgsMapLayer]:
    """Return the publication's layers that carry a version stamp.

    This is the single definition of "the publication is open": unstamped
    layers are not counted.
    """
    return [
        layer
        for layer in find_publication_layers(project_id, publication_id)
        if opened_publication_version(layer) is not None
    ]


def opened_publication_versions(project_id: str, publication_id: str) -> set[int]:
    """Return the distinct versions stamped on a publication's open layers.

    An empty set means the publication is not open.
    """
    return {
        cast(int, opened_publication_version(layer))
        for layer in find_opened_publication_layers(project_id, publication_id)
    }


def remove_publication_groups(project_id: str, publication_id: str) -> None:
    """Remove a publication's root groups and any Rana groups left empty.

    Empty ancestors are removed up to the first group that still has
    children or does not belong to Rana (no ``project_id`` metadata).
    """
    for group in find_publication_root_groups(project_id, publication_id):
        parent = group.parent()
        if not isinstance(parent, QgsLayerTreeGroup):
            continue
        parent.removeChildNode(group)
        remove_empty_rana_groups(parent)


def remove_empty_rana_groups(group: QgsLayerTreeGroup) -> None:
    """Remove *group* and its ancestors while they are empty Rana groups."""
    while (
        not group.children()
        and group.customProperty(GROUP_PROJECT_ID_KEY) is not None
        and isinstance(parent := group.parent(), QgsLayerTreeGroup)
    ):
        parent.removeChildNode(group)
        group = parent


def set_opened_publication_version(
    project_id: str, publication_id: str, version: int
) -> None:
    """Stamp *version* on every open publication layer and publication group.

    Layers are matched on their publication reference and groups on stable
    ``project_id``/``publication_id`` metadata, so neither depends on where
    they sit in the layer tree or on display names. Does nothing when the
    publication is not open.
    """
    for layer in find_publication_layers(project_id, publication_id):
        stamp_publication_version(layer, version)
    for group in find_publication_root_groups(project_id, publication_id):
        group.setCustomProperty(PUBLICATION_VERSION_KEY, version)


def find_schematisation_group(db_filepath: str) -> Optional[QgsLayerTreeGroup]:
    """Find the open schematisation group for a database path."""
    project = QgsProject.instance()
    assert project is not None
    target = Path(db_filepath).expanduser().resolve()

    def find(group: QgsLayerTreeGroup) -> Optional[QgsLayerTreeGroup]:
        for child in group.children():
            if not isinstance(child, QgsLayerTreeGroup):
                continue
            child_filepath = child.customProperty("rana/schematisation_db_filepath")
            if child_filepath and Path(child_filepath).expanduser().resolve() == target:
                return child
            match = find(child)
            if match is not None:
                return match
        return None

    root = project.layerTreeRoot()
    assert root is not None
    return find(root)


def add_layer_to_group(
    layer: QgsMapLayer, group: QgsLayerTreeGroup, order_key: tuple[int, str]
) -> None:
    """Add *layer* to *group* at the position given by *order_key*.

    An existing layer with the same name and source is replaced. Children
    without an order key are never moved.
    """
    project = QgsProject.instance()
    assert project is not None

    for child in group.children():
        if isinstance(child, QgsLayerTreeLayer):
            existing = child.layer()
            if (
                existing is not None
                and existing.name() == layer.name()
                and existing.source() == layer.source()
            ):
                project.removeMapLayer(existing.id())
                break

    set_order_key(layer, order_key)
    insert_index = order_key_insert_index(
        [node_order_key(child) for child in group.children()], order_key
    )
    project.addMapLayer(layer, False)
    group.insertLayer(insert_index, layer)


def add_layer_to_qgs_project(layer: QgsMapLayer) -> None:
    """Add a temporary layer directly to the current project root."""
    project = QgsProject.instance()
    assert project is not None
    project.addMapLayer(layer)
    layer.setFlags(layer.flags() | QgsMapLayer.LayerFlag.Removable)


def open_raster_layer_from_file(
    local_file_path: str,
    display_name: str,
    group: QgsLayerTreeGroup,
    qml_path: Optional[Path] = None,
) -> Optional[QgsRasterLayer]:
    """Construct a raster layer and apply its QML, without adding it.

    The QML is ``qml_path``, or the sidecar next to the raster when omitted.
    A QML that does not exist means the raster has no style.

    The caller adds the returned layer to the group and writes any Rana
    bookkeeping afterwards, since loading a style replaces custom properties.
    An empty group is removed when the raster cannot be opened.
    """
    layer = QgsRasterLayer(local_file_path, display_name)
    if not layer.isValid():
        if not group.children() and isinstance(
            parent := group.parent(), QgsLayerTreeGroup
        ):
            parent.removeChildNode(group)
        return None
    if qml_path is None:
        qml_path = get_qml_path_for_raster(local_file_path)
    if qml_path.exists():
        # The download already strips freshly fetched styles. This repeat is
        # an idempotent safety net for sidecars it never saw: files left in
        # the cache by an older plugin version, or placed there by hand.
        strip_rana_properties_from_qml(qml_path)
        layer.loadNamedStyle(str(qml_path))
    return layer


LayerT = TypeVar("LayerT", bound=QgsMapLayer)


def find_open_same_version_layer(
    group: QgsLayerTreeGroup,
    ref: RanaFileLayerRef,
    name: str,
    layer_type: type[LayerT],
) -> Optional[LayerT]:
    """Return the layer in *group* that is *ref* at the same file version.

    Matches project, file and a non-empty ``file_ref``, plus the layer name and
    type. The stored layer id is ignored on purpose: opening a single layer
    stores one while opening the whole file stores none, and both routes must
    find each other. Returns the first match, or None when there is none.
    """
    if not ref.file_ref:
        return None
    candidates = []
    for child in group.children():
        existing = child.layer() if isinstance(child, QgsLayerTreeLayer) else None
        if not isinstance(existing, layer_type) or existing.name() != name:
            continue
        existing_ref = RanaFileLayerRef.from_layer(existing)
        if (
            existing_ref is not None
            and existing_ref.project_id == ref.project_id
            and existing_ref.file_id == ref.file_id
            and existing_ref.file_ref == ref.file_ref
        ):
            candidates.append(existing)
    return candidates[0] if candidates else None


def open_rana_file_raster(
    local_file_path: str,
    parents: list[str],
    ref: RanaFileLayerRef,
) -> Optional[QgsRasterLayer]:
    """Open a Rana raster file into the layer panel."""
    display_name = Path(local_file_path).name
    group = find_or_create_rana_file_group(parents, ref.project_id)
    kept = find_open_same_version_layer(group, ref, display_name, QgsRasterLayer)
    if kept is not None:
        return kept
    layer = open_raster_layer_from_file(local_file_path, display_name, group)
    if layer is None:
        return None
    # The style was applied during construction above, including any Rana
    # bookkeeping still stored in it. Rana's own bookkeeping is written after
    # the style so the stale flags are not what remains.
    set_rana_refs(layer, ref)
    attach_dirty_tracking(layer)
    add_layer_to_group(layer, group, (0, display_name.lower()))
    return layer


def build_wms_layer(href: str, layer_info: dict) -> QgsRasterLayer:
    """Construct a WMS raster layer for one descriptor layer, without adding it."""
    quri = QgsDataSourceUri()
    quri.setParam("layers", layer_info["code"])
    quri.setParam("styles", "")
    quri.setParam("format", "image/png")
    quri.setParam("url", href)
    quri.setAuthConfigId(get_authcfg_id())
    return QgsRasterLayer(
        bytes(quri.encodedUri()).decode(),
        f"{layer_info['name']} ({layer_info['label']})",
        "wms",
    )


def open_rana_publication_wms(
    href: str,
    layer_info: dict,
    parents: list[PathSegment],
    layer_segment: PathSegment,
    publication_version: int | str,
    ref: RanaPublicationLayerRef,
) -> Optional[QgsRasterLayer]:
    """Open one scenario WMS layer read-only into its publication group.

    Nothing is downloaded: the layer streams from the WMS endpoint.
    """
    group = find_or_create_publication_groups(
        parents, ref.project_id, ref.publication_id, publication_version
    )
    layer = build_wms_layer(href, layer_info)
    if not layer.isValid():
        if not group.children() and isinstance(
            parent := group.parent(), QgsLayerTreeGroup
        ):
            parent.removeChildNode(group)
        return None
    add_layer_to_group(layer, group, publication_order_key(layer_segment))
    ref.apply_to(layer)
    stamp_publication_version(layer, publication_version)
    return layer


def open_rana_file_wms(
    descriptor: dict,
    layers: list[dict] | None,
    parents: list[str],
    project_id: str,
) -> list[QgsRasterLayer]:
    """Open the descriptor's WMS layers into the Rana layer tree."""
    links = descriptor.get("links")
    if not isinstance(links, list):
        return []
    wms_link = next(
        (link for link in links if isinstance(link, dict) and link.get("rel") == "wms"),
        None,
    )
    if not isinstance(wms_link, dict) or not wms_link.get("href"):
        return []

    if not layers:
        return []
    group = find_or_create_rana_file_group(parents, project_id)
    opened_layers = []
    for layer_info in layers:
        if not isinstance(layer_info, dict) or not all(
            layer_info.get(key) for key in ("code", "name", "label")
        ):
            continue
        layer = build_wms_layer(wms_link["href"], layer_info)
        if layer.isValid():
            add_layer_to_group(layer, group, (0, layer.name().lower()))
            opened_layers.append(layer)
    return opened_layers


def open_vector_layer_from_file(
    local_file_path: str,
    rana_layer_name: str,
    display_name: str,
    group: QgsLayerTreeGroup,
    order_key: tuple[int, str],
    qml_path: Optional[Path] = None,
) -> Optional[QgsVectorLayer]:
    """Construct an OGR vector layer, apply its QML, and add it to a group.

    The QML is ``qml_path``, or the layer's sidecar next to the file when
    omitted. A QML that does not exist means the layer has no style.

    The caller can configure the returned layer after this function returns.
    This is deliberately after styling, since loading a style replaces custom
    properties. An empty group is removed when the layer cannot be opened.

    ``rana_layer_name`` is the layer name inside the file (the descriptor's
    ``meta.layers[].name``, not its id). ``get_rana_layer_name()`` reads it
    back from the URI when uploading styles.
    """
    layer_uri = f"{local_file_path}|layername={rana_layer_name}"
    layer = QgsVectorLayer(layer_uri, display_name, "ogr")
    if not layer.isValid():
        if not group.children() and isinstance(
            parent := group.parent(), QgsLayerTreeGroup
        ):
            parent.removeChildNode(group)
        return None
    if qml_path is None:
        qml_path = Path(local_file_path).parent / get_qml_name_for_layer(
            rana_layer_name
        )
    if qml_path.exists():
        strip_rana_properties_from_qml(qml_path)
        layer.loadNamedStyle(str(qml_path))
    add_layer_to_group(layer, group, order_key)
    return layer


def open_rana_file_vector_layer(
    local_file_path: str,
    layer_name: str,
    parents: list[str],
    ref: RanaFileLayerRef,
) -> Optional[QgsVectorLayer]:
    """Open a single vector layer into the layer panel."""

    group = find_or_create_rana_file_group(parents, ref.project_id)
    kept = find_open_same_version_layer(group, ref, layer_name, QgsVectorLayer)
    if kept is not None:
        return kept
    layer = open_vector_layer_from_file(
        local_file_path,
        layer_name,
        layer_name,
        group,
        (0, layer_name.lower()),
    )
    if layer is not None:
        set_rana_refs(layer, ref)
        attach_dirty_tracking(layer)
    return layer


def open_rana_publication_vector_layer(
    local_file_path: str,
    display_name: str,
    parents: list[PathSegment],
    layer_segment: PathSegment,
    publication_version: int | str,
    ref: RanaPublicationLayerRef,
    rana_layer_name: str | None,
    qml_path: Path,
) -> Optional[QgsVectorLayer]:
    """Open a publication vector layer read-only into its publication group.

    The layer's style, if one was downloaded to ``qml_path``, is applied before the
    metadata is written so the style cannot overwrite it. ``rana_layer_name`` is
    the descriptor's layer name, while ``ref.layer_in_file`` remains the
    descriptor layer id. Returns None, without creating any group, when the
    resolved name is missing.
    """
    if not rana_layer_name:
        return None
    group = find_or_create_publication_groups(
        parents, ref.project_id, ref.publication_id, publication_version
    )
    layer = open_vector_layer_from_file(
        local_file_path,
        rana_layer_name,
        display_name,
        group,
        publication_order_key(layer_segment),
        qml_path,
    )
    if layer is not None:
        ref.apply_to(layer)
        stamp_publication_version(layer, publication_version)
        layer.setReadOnly(True)
        attach_style_dirty_tracking(layer)
    return layer


def open_rana_publication_raster(
    local_file_path: str,
    display_name: str,
    parents: list[PathSegment],
    layer_segment: PathSegment,
    publication_version: int | str,
    ref: RanaPublicationLayerRef,
    qml_path: Path,
) -> Optional[QgsRasterLayer]:
    """Open a publication raster into its publication group.

    The layer's style, if one was downloaded to ``qml_path``, is applied before the
    metadata is written so the style cannot overwrite it. Rasters have no
    setReadOnly(), so only the metadata is stamped.
    """
    group = find_or_create_publication_groups(
        parents, ref.project_id, ref.publication_id, publication_version
    )
    layer = open_raster_layer_from_file(local_file_path, display_name, group, qml_path)
    if layer is None:
        return None
    add_layer_to_group(layer, group, publication_order_key(layer_segment))
    ref.apply_to(layer)
    stamp_publication_version(layer, publication_version)
    attach_style_dirty_tracking(layer)
    # QGIS rasters have no edit mode and no setReadOnly(), so they are already
    # read-only in the sense that matters here: nothing in the panel writes them.
    return layer


def open_rana_vector_layers(
    local_file_path: str,
    layer_names: list[str],
    parents: list[str],
    ref: RanaFileLayerRef,
) -> list[QgsVectorLayer]:
    """Open all named layers from a vector file into the layer panel."""
    layers = []
    for name in layer_names:
        layer = open_rana_file_vector_layer(local_file_path, name, parents, ref)
        if layer is not None:
            layers.append(layer)
    return layers


def open_rana_schematisation(
    communication: "UICommunication",
    project_id: str,
    local_schematisation: "LocalSchematisation | None",
    revision_number: int,
    wip_replace_requested: bool,
    parents: list[str],
    group_name: str,
    geopackage_filepath: str | None = None,
) -> None:
    """Open a downloaded schematisation in the schematisation editor."""
    communication.clear_message_bar()
    if not local_schematisation:
        communication.log_warn("Unable to load local schematisation")
        return

    assert revision_number in local_schematisation.revisions
    schematisation_id = (
        local_schematisation.id
        if hasattr(local_schematisation, "id")
        else local_schematisation.schematisation_id
    )
    revision = (
        local_schematisation.wip_revision
        if wip_replace_requested
        else local_schematisation.revisions[revision_number]
    )
    # The schematisation editor creates the group itself, so pass the index at
    # which it should be created. The group can't be moved afterwards: detaching
    # a group from the layer tree makes QGIS remove its layers from the project.
    gpkg_path = geopackage_filepath or revision.schematisation_db_filepath
    if not gpkg_path:
        communication.bar_warn(
            f"No schematisation database found for revision {revision_number}."
        )
        return
    order_key = (1, group_name.lower())
    parent_group = find_or_create_rana_file_group(
        parents, project_id, leaf_is_file=False
    )
    # The editor first removes an existing group with the same name or for the
    # same gpkg, so leave that group out when computing the index. Paths are
    # compared with os.path.normpath because that is how the editor compares them.
    loaded_path = os.path.normpath(gpkg_path)
    sibling_keys = []
    for child in parent_group.children():
        editor_path = child.customProperty(SCHEMATISATION_EDITOR_GPKG_PATH_KEY)
        if child.name() == group_name or (
            editor_path and os.path.normpath(editor_path) == loaded_path
        ):
            continue
        sibling_keys.append(node_order_key(child))
    group_index = order_key_insert_index(sibling_keys, order_key)
    # After removing the existing group, the editor also removes its parent groups
    # that became empty, and then recreates them at the end without Rana metadata.
    # A temporary empty group keeps the parents non-empty so they stay in place.
    placeholder = parent_group.addGroup("")
    assert placeholder is not None
    try:
        loaded_group_name = load_local_schematisation(
            communication,
            local_schematisation=revision,
            action=BuildOptionActions.DOWNLOADED,
            custom_geopackage_filepath=geopackage_filepath,
            parents=parents,
            group_name=group_name,
            group_index=group_index,
        )
    finally:
        parent_group.removeChildNode(placeholder)
    if loaded_group_name is not None:
        group = find_or_create_rana_file_group(
            parents + [loaded_group_name], project_id
        )
        # An editor without group_index support appends the group. Only key it
        # when it ended up at its keyed position, so that later insertions don't
        # treat a misplaced group as a reference point.
        if parent_group.children().index(group) == group_index:
            set_order_key(group, order_key)
        group.setCustomProperty(GROUP_SCHEMATISATION_ID_KEY, schematisation_id)
        group.setCustomProperty(GROUP_REVISION_NUMBER_KEY, revision_number)
        group.setCustomProperty(
            "rana/schematisation_db_filepath", revision.schematisation_db_filepath
        )
    wip_revision = local_schematisation.wip_revision
    if wip_revision is not None:
        settings = QSettings("3di", "qgisplugin")
        settings.setValue("last_used_geopackage_path", wip_revision.schematisation_dir)


def open_scenario_results_in_results_analysis(
    local_dir: str, project: dict, file_item: dict, communication
) -> None:
    result_path = Path(local_dir) / "results_3di.nc"
    admin_path = Path(local_dir) / "gridadmin.h5"
    if not result_path.exists() or not admin_path.exists():
        return

    ra_tool = get_threedi_results_analysis_tool_instance()
    if ra_tool is None or not hasattr(ra_tool, "load_result"):
        communication.bar_warn(
            "Cannot add results as layer without Rana Results Analysis plugin."
        )
        return

    group_path = [project.get("name", ""), "files"] + file_item["id"].split("/")
    try:
        ra_tool.load_result(
            result_path,
            admin_path,
            layer_path=group_path,
        )
    except TypeError as error:
        if "group_path" not in str(error):
            raise
        try:
            ra_tool.load_result(
                result_path, admin_path, project=project.get("name", "")
            )
        except TypeError as error:
            if "project" not in str(error):
                raise
            communication.log_warn(
                "Rana Results Analysis is not up to date; results will not be "
                "organized by project. Please update the plugin."
            )
            ra_tool.load_result(result_path, admin_path)

    if not ra_tool.dockwidget.isVisible():
        ra_tool.toggle_results_manager.run()


def get_vector_layer_names(local_file_path: str) -> list[str]:
    """Discover vector layer names from a file on disk using OGR."""
    from osgeo import ogr

    ds = ogr.Open(local_file_path)
    if ds is None:
        return []
    names = [ds.GetLayerByIndex(i).GetName() for i in range(ds.GetLayerCount())]
    ds = None
    return names
