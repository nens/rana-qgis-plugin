from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Optional, TypeVar, cast

from qgis.core import (
    QgsDataSourceUri,
    QgsLayerTreeGroup,
    QgsLayerTreeLayer,
    QgsMapLayer,
    QgsProject,
    QgsRasterLayer,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import (
    QObject,
    QSettings,
)

from rana_qgis_plugin.auth import get_authcfg_id
from rana_qgis_plugin.layer_management.layer_dirty_flags import (
    DATA_FINGERPRINT_PROPERTY,
    attach_dirty_tracking,
    clear_data_sync_state,
)
from rana_qgis_plugin.simulation.utils import (
    BuildOptionActions,
    load_local_schematisation,
)
from rana_qgis_plugin.utils.api import (
    get_tenant_file_descriptor,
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


class LayerManager(QObject):
    # NOTE: not really sure why this is a class, there is barely any state
    def __init__(self, communication, parent):
        super().__init__(parent)
        self.communication = communication
        self.project_inst = QgsProject.instance()
        assert self.project_inst is not None
        self.root = self.project_inst.layerTreeRoot()

    def add_from_file(self, project_name, local_file_path: str, file: dict):
        raise NotImplementedError

    def _add_layer_from_raster_file(
        self,
        local_file_path: str,
        file: dict,
        parents: list,
        display_name: Optional[str] = None,
    ):
        file_name = Path(file["id"]).name
        layer = self._create_and_add_layer(
            QgsRasterLayer,
            parents=parents,
            layer_args=[local_file_path, display_name or file_name],
        )
        if layer:
            self._unlock_layer(layer)
            self.communication.bar_info(
                f"Added layer {file_name}"
                + (f" to group {'/'.join(parents)}." if parents else ".")
            )
        else:
            self.communication.show_warn(f"Failed to add layer {file_name}.")

    def _add_all_layers_from_vector_file(
        self, local_file_path: str, file: dict, parents: Optional[list[str]] = None
    ):
        descriptor = get_tenant_file_descriptor(file["descriptor_id"])
        file_name = Path(file["id"]).name
        parents = (parents or []) + [file_name]
        if descriptor is None or not isinstance(descriptor.get("meta"), dict):
            self.communication.show_warn(
                f"No metadata found for {file_name}, processing probably has not finished yet."
            )
            return
        layers = descriptor["meta"].get("layers", [])
        if not layers:
            self.communication.show_warn(f"No layers found in {file_name}.")
            return
        for file_layer in layers:
            self._add_layers_from_vector_file(
                file_layer["name"], local_file_path, file, parents=parents
            )
        self.communication.bar_info(
            f"Added layers from {file_name}"
            + (f" to group {'/'.join(parents)}." if parents else ".")
        )

    def _add_layers_from_vector_file(
        self,
        layer_name,
        local_file_path: str,
        file: dict,
        parents: Optional[list[str]] = None,
    ):
        layer_uri = f"{local_file_path}|layername={layer_name}"
        layer = self._create_and_add_layer(
            QgsVectorLayer,
            layer_args=[layer_uri, layer_name, "ogr"],
            parents=parents,
        )
        if layer:
            qml_path = Path(local_file_path).parent.joinpath(
                get_qml_name_for_layer(layer_name)
            )
            if qml_path.exists():
                strip_rana_properties_from_qml(qml_path)
                layer.loadNamedStyle(str(qml_path))
                layer.triggerRepaint()
            self._unlock_layer(layer)
        else:
            self.communication.show_error(
                f"Failed to add {layer_name} layer from: {Path(file['id']).name}"
            )

    def _add_layer_from_scenario(self, local_file_path: str, file: dict, project: str):
        # if zip file, do nothing, else try to load in results analysis
        if local_file_path.endswith(".zip"):
            return
        ra_tool = get_threedi_results_analysis_tool_instance()
        # Check whether result and gridadmin exist in the target folder
        result_path = Path(local_file_path).joinpath("results_3di.nc")
        admin_path = Path(local_file_path).joinpath("gridadmin.h5")
        if result_path.exists() and admin_path.exists():
            if hasattr(ra_tool, "load_result"):
                if self.communication.ask(
                    self.parent(),
                    "Rana",
                    "Do you want to add the results of this simulation to the current project so you can analyse them with Results Analysis?",
                ):
                    try:
                        ra_tool.load_result(result_path, admin_path, project=project)
                    except TypeError as e:
                        if "project" in str(e):
                            # Warn and fall back on old syntax and behavior
                            self.communication.show_warn(
                                "Rana results analysis is not up to date and therefore the results layers will not be organized by project. Please update the plugin."
                            )
                            ra_tool.load_result(result_path, admin_path)
                        else:
                            raise
                    if not ra_tool.dockwidget.isVisible():
                        ra_tool.toggle_results_manager.run()  # also does some initialisation
            else:
                self.communication.show_warn(
                    "Cannot add results as layer without Rana Results Analysis plugin"
                )

    def add_layer(self, layer, parents: Optional[list[str]] = None):
        root = cast(QgsLayerTreeGroup, self.root)
        if parents:
            for parent in parents:
                existing_group = root.findGroup(parent)
                if existing_group is None:
                    new_group = root.addGroup(parent)
                    if new_group is None:
                        raise RuntimeError(
                            f"Unable to create layer tree group: {parent}"
                        )
                    root = new_group
                else:
                    root = existing_group
        # Check if layer with same name and source already exists in root
        child_layers = []
        for child in root.children():
            if isinstance(child, QgsLayerTreeLayer):
                child_layer = child.layer()
                if child_layer is not None:
                    child_layers.append(child_layer)
        existing_layer = next(
            (
                child_layer
                for child_layer in child_layers
                if child_layer.name() == layer.name()
                and child_layer.source() == layer.source()
            ),
            None,
        )
        insert_index = len(root.children())
        # If the layer already exists, remove it first and then replace with the current layer
        if existing_layer:
            # Get the index of the existing layer before removing it
            existing_node = root.findLayer(existing_layer.id())
            if existing_node:
                node_parent = existing_node.parent()
                if node_parent is None:
                    raise RuntimeError("Existing layer tree node has no parent")
                insert_index = node_parent.children().index(existing_node)
            project = self.project_inst
            assert project is not None
            project.removeMapLayer(existing_layer.id())
        project = self.project_inst
        assert project is not None
        project.addMapLayer(layer, False)
        root.insertLayer(insert_index, layer)

    def _create_and_add_layer(
        self, layer_class: Any, parents: Optional[list[str]], layer_args: list
    ) -> Optional[QgsMapLayer]:
        layer = layer_class(*layer_args)
        if layer.isValid():
            self.add_layer(layer, parents)
            return layer
        return None

    def _unlock_layer(self, layer):
        # Add the 'Removable' flag explicitly to prevent settings in the source from locking the layer'
        current_flags = layer.flags()
        new_flags = current_flags | QgsMapLayer.LayerFlag.Removable
        layer.setFlags(new_flags)

    def _add_wms_for_layer(self, layer, link, parents):
        quri = QgsDataSourceUri()
        quri.setParam("layers", layer["code"])
        quri.setParam("styles", "")
        quri.setParam("format", "image/png")
        quri.setParam("url", link["href"])
        # the wms provider will take care to expand authcfg URI parameter with credential
        # just before setting the HTTP connection.
        quri.setAuthConfigId(get_authcfg_id())
        self._create_and_add_layer(
            QgsRasterLayer,
            parents=parents,
            layer_args=[
                bytes(quri.encodedUri()).decode(),
                f"{layer['name']} ({layer['label']})",
                "wms",
            ],
        )

    def _add_from_wms(self, file: dict, layers: list, parents: list[str]):
        descriptor = get_tenant_file_descriptor(file["descriptor_id"])
        if descriptor is None or not isinstance(descriptor.get("links"), list):
            self.communication.show_error(
                f"Cannot add wms layer(s) from {Path(file['id']).name}"
            )
            return
        wms_link = next(
            (link for link in descriptor["links"] if link["rel"] == "wms"), None
        )
        if wms_link:
            if len(layers) == 0:
                self.communication.bar_info("No layers present in this file.")
                return
            for layer in layers:
                self._add_wms_for_layer(layer, wms_link, parents=parents)
            self.communication.bar_info(
                f"Added layers from {Path(file['id']).name} to group {'/'.join(parents)}."
            )
        else:
            self.communication.show_error(
                f"Cannot add wms layer(s) from {Path(file['id']).name}"
            )


class PublicationLayerManager(LayerManager):
    def __init__(
        self,
        communication,
        parent,
        publication_tree: list[str],
        display_name: str,
        layer_in_file: Optional[str] = None,
    ):
        super().__init__(communication, parent)
        self.publication_tree = publication_tree
        self.display_name = display_name
        self.layer_in_file = layer_in_file

    def add_from_wms(self, project_name, file: dict):
        parents = [project_name, "publications"] + self.publication_tree
        descriptor = get_tenant_file_descriptor(file["descriptor_id"])
        if descriptor is None or not isinstance(descriptor.get("meta"), dict):
            self.communication.show_error(f"Failed to add {self.display_name} from WMS")
            return
        # match layer_in_file to code to retrieve the full layer data
        layer = next(
            (
                layer
                for layer in descriptor["meta"]["layers"]
                if layer["code"] == self.layer_in_file
            ),
            None,
        )
        if layer:
            super()._add_from_wms(file, [layer], parents=parents)
        else:
            self.communication.show_error(f"Failed to add {self.display_name} from WMS")

    def add_from_file(self, project_name, local_file_path: str, file: dict):
        # Save the last modified date of the downloaded file in QSettings
        parents = [project_name, "publications"] + self.publication_tree
        last_modified_key = f"{project_name}/{file['id']}/last_modified"
        QSettings().setValue(last_modified_key, file["last_modified"])
        if file.get("data_type") == "scenario" and self.layer_in_file:
            self.add_from_wms(project_name, file)
        elif file.get("data_type") == "raster":
            self._add_layer_from_raster_file(
                local_file_path, file, parents=parents, display_name=self.display_name
            )
        elif file.get("data_type") == "vector" and self.layer_in_file:
            self._add_layers_from_vector_file(
                self.layer_in_file, local_file_path, file, parents=parents
            )


def open_file_via_layer_manager(
    project: dict, file: dict, local_file_path: str, layer_manager: LayerManager
):
    if file["data_type"] in ["scenario", "vector", "raster"]:
        layer_manager.add_from_file(project["name"], local_file_path, file)


# ---------------------------------------------------------------------------
# New module-level functions for Rana data-item-driven layer opening.
# The legacy LayerManager classes above remain as reference until all
# functionality (WMS, scenario, schematisation, publications) is ported.
# ---------------------------------------------------------------------------

_GROUP_PROJECT_ID_KEY = "rana/project_id"
_GROUP_PATH_SEGMENT_KEY = "rana/path_segment"
_GROUP_SCHEMATISATION_ID_KEY = "rana/schematisation_id"
_GROUP_REVISION_NUMBER_KEY = "rana/revision_number"
_GROUP_PUBLICATION_ID_KEY = "rana/publication_id"
_GROUP_PUBLICATION_VERSION_KEY = "rana/publication_version"
# Project group and "publications" group, shared by all publications of a project.
_PUBLICATION_SHARED_DEPTH = 2


_RanaLayerRefT = TypeVar("_RanaLayerRefT", bound="RanaLayerRef")

RANA_REF_KIND_KEY = "rana/ref_kind"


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

        Returns None unless the stored kind matches ``cls.KIND``.
        """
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

    KIND: ClassVar[str] = "file"
    PROPERTY_KEYS: ClassVar[dict[str, str]] = {
        "project_id": "rana/project_id",
        "file_id": "rana/file_id",
        "descriptor_id": "rana/descriptor_id",
        "layer_id": "rana/layer_id",
        "project_name": "rana/project_name",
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

    KIND: ClassVar[str] = "publication"
    PROPERTY_KEYS: ClassVar[dict[str, str]] = {
        "project_id": "rana/project_id",
        "publication_id": "rana/publication_id",
        "node_path": "rana/publication_node_path",
        "file_id": "rana/file_id",
        "descriptor_id": "rana/descriptor_id",
        "layer_in_file": "rana/layer_in_file",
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


def find_or_create_rana_group(
    parent: QgsLayerTreeGroup, segment: str, project_id: str
) -> QgsLayerTreeGroup:
    """Find an existing child group matching Rana metadata, or create one."""
    untagged_match = None
    for child in parent.children():
        if not isinstance(child, QgsLayerTreeGroup):
            continue
        child_segment = child.customProperty(_GROUP_PATH_SEGMENT_KEY)
        child_project = child.customProperty(_GROUP_PROJECT_ID_KEY)
        if child_segment == segment and child_project == project_id:
            return child
        # Adopt groups created without Rana metadata (e.g. by the
        # schematisation editor) if they match by name.
        if child_segment is None and child_project is None and child.name() == segment:
            untagged_match = child
    if untagged_match is not None:
        untagged_match.setCustomProperty(_GROUP_PROJECT_ID_KEY, project_id)
        untagged_match.setCustomProperty(_GROUP_PATH_SEGMENT_KEY, segment)
        return untagged_match
    group = parent.addGroup(segment)
    assert group is not None
    group.setCustomProperty(_GROUP_PROJECT_ID_KEY, project_id)
    group.setCustomProperty(_GROUP_PATH_SEGMENT_KEY, segment)
    return group


_CANONICAL_GROUP_ORDER = {"files": 0, "publications": 1}


def add_group_in_canonical_order(
    parent: QgsLayerTreeGroup, segment: str
) -> QgsLayerTreeGroup:
    """Add a child group, placing well-known siblings in canonical order.

    Groups named ``files`` come before ``publications`` regardless of which
    was opened first. Other segments are appended as usual.
    """
    rank = _CANONICAL_GROUP_ORDER.get(segment)
    if rank is None:
        group = parent.addGroup(segment)
    else:
        insert_index = len(parent.children())
        for index, child in enumerate(parent.children()):
            if not isinstance(child, QgsLayerTreeGroup):
                continue
            child_segment = (
                child.customProperty(_GROUP_PATH_SEGMENT_KEY) or child.name()
            )
            child_rank = _CANONICAL_GROUP_ORDER.get(child_segment)
            if child_rank is not None and child_rank > rank:
                insert_index = index
                break
        group = parent.insertGroup(insert_index, segment)
    assert group is not None
    return group


def find_or_create_groups(
    parents: list[PathSegment],
    identity_metadata: dict[str, str],
    update_metadata: Optional[dict[str, str | int]] = None,
    parent: Optional[QgsLayerTreeGroup] = None,
) -> QgsLayerTreeGroup:
    """Find or create a tagged layer-tree path.

    Each segment is matched by its key, stored as the ``rana/path_segment``
    property, and every key/value pair in ``identity_metadata``. New groups
    are shown with the segment's name and receive both the path property and
    identity metadata. ``update_metadata`` is applied to the
    final group after the path has been found, which is useful for mutable
    values such as a publication version. When ``parent`` is omitted, the
    path starts at the current QGIS project's layer-tree root.

    Args:
        parents: Ordered segments forming the path to create or find.
        identity_metadata: Properties that identify the path's owner.
        update_metadata: Properties to write on the final group after lookup.
        parent: Existing group below which to resolve ``parents``.

    Returns:
        The final group in the resolved path.
    """
    project = QgsProject.instance()
    assert project is not None
    root = project.layerTreeRoot()
    assert root is not None
    current: QgsLayerTreeGroup = parent or root
    for segment in parents:
        match = None
        untagged_match = None
        for child in current.children():
            if not isinstance(child, QgsLayerTreeGroup):
                continue
            if child.customProperty(_GROUP_PATH_SEGMENT_KEY) != segment.key:
                continue
            if all(
                child.customProperty(key) == value
                for key, value in identity_metadata.items()
            ):
                match = child
                break
            if not identity_metadata and child.name() == segment.name:
                untagged_match = child
        if match is None:
            match = untagged_match or add_group_in_canonical_order(
                current, segment.name
            )
            assert match is not None
            match.setCustomProperty(_GROUP_PATH_SEGMENT_KEY, segment.key)
            for key, value in identity_metadata.items():
                match.setCustomProperty(key, value)
        current = match
    if update_metadata:
        for update_key, update_value in update_metadata.items():
            current.setCustomProperty(update_key, update_value)
    return current


def find_or_create_rana_file_group(
    parents: list[str], project_id: str
) -> QgsLayerTreeGroup:
    """Walk *parents* names, creating Rana file groups as needed.

    File paths are unique within a folder, so each name is also the key.
    """
    return find_or_create_groups(
        [PathSegment.from_name(name) for name in parents],
        {"rana/project_id": project_id},
    )


def find_or_create_publication_groups(
    parents: list[PathSegment],
    project_id: str,
    publication_id: str,
    publication_version: int | str,
) -> QgsLayerTreeGroup:
    """Walk the publication tree, reusing groups with matching metadata.

    The project and ``publications`` groups are shared by every publication
    of the project, so they are identified by ``project_id`` alone. The groups
    below them are identified by ``publication_id`` as well.

    Args:
        parents: Complete path: project group, ``publications``, then the
            publication's own groups.
        project_id: Rana project owning the publication.
        publication_id: Publication identifying the groups below the shared root.
        publication_version: Version stamp written when the path is opened.

    Returns:
        The final group in the publication path.
    """
    shared_root = find_or_create_groups(
        parents[:_PUBLICATION_SHARED_DEPTH], {_GROUP_PROJECT_ID_KEY: project_id}
    )
    return find_or_create_groups(
        parents[_PUBLICATION_SHARED_DEPTH:],
        {
            _GROUP_PROJECT_ID_KEY: project_id,
            _GROUP_PUBLICATION_ID_KEY: publication_id,
        },
        {_GROUP_PUBLICATION_VERSION_KEY: publication_version},
        parent=shared_root,
    )


def publication_layer_path_and_ref(
    project: dict, publication: dict, file_data: RanaPublicationFileData
) -> tuple[list[PathSegment], RanaPublicationLayerRef]:
    """Return the layer-tree path and Rana reference for a publication layer.

    The path runs from the project group through ``publications`` and the
    publication to the layer's map and folders. The reference's node path
    uses the segment keys, so same-named sibling folders stay distinct.
    """
    parents = [
        PathSegment.from_name(project["name"]),
        PathSegment.from_name("publications"),
        PathSegment.from_name(publication["name"]),
        *file_data.file_tree,
    ]
    file_item = file_data.file
    ref = RanaPublicationLayerRef(
        project_id=project["id"],
        publication_id=publication["id"],
        file_id=file_item["id"],
        node_path="/".join(
            [*(segment.key for segment in file_data.file_tree), file_data.display_name]
        ),
        descriptor_id=file_item.get("descriptor_id"),
        layer_in_file=file_data.layer_in_file,
    )
    return parents, ref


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


def add_layer_to_group(layer: QgsMapLayer, group: QgsLayerTreeGroup) -> None:
    """Add *layer* to *group*, replacing an existing layer with the same source."""
    project = QgsProject.instance()
    assert project is not None

    existing_layers = []
    for child in group.children():
        if isinstance(child, QgsLayerTreeLayer):
            child_layer = child.layer()
            if child_layer is not None:
                existing_layers.append(child_layer)
    insert_index = len(group.children())
    for existing in existing_layers:
        if existing.name() == layer.name() and existing.source() == layer.source():
            node = group.findLayer(existing.id())
            if node:
                parent = node.parent()
                assert parent is not None
                insert_index = parent.children().index(node)
            project.removeMapLayer(existing.id())
            break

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
) -> Optional[QgsRasterLayer]:
    """Construct a raster layer and apply its QML sidecar, without adding it.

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
    qml_path = get_qml_path_for_raster(local_file_path)
    if qml_path.exists():
        # The download already strips freshly fetched styles. This repeat is
        # an idempotent safety net for sidecars it never saw: files left in
        # the cache by an older plugin version, or placed there by hand.
        strip_rana_properties_from_qml(qml_path)
        layer.loadNamedStyle(str(qml_path))
    return layer


def open_rana_file_raster(
    local_file_path: str,
    parents: list[str],
    ref: RanaFileLayerRef,
) -> Optional[QgsRasterLayer]:
    """Open a Rana raster file into the layer panel."""
    display_name = Path(local_file_path).name
    group = find_or_create_rana_file_group(parents, ref.project_id)
    layer = open_raster_layer_from_file(local_file_path, display_name, group)
    if layer is None:
        return None
    # The style was applied during construction above, including any Rana
    # bookkeeping still stored in it. Rana's own bookkeeping is written after
    # the style so the stale flags are not what remains.
    set_rana_refs(layer, ref)
    attach_dirty_tracking(layer)
    add_layer_to_group(layer, group)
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
    add_layer_to_group(layer, group)
    ref.apply_to(layer)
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
            add_layer_to_group(layer, group)
            opened_layers.append(layer)
    return opened_layers


def open_vector_layer_from_file(
    local_file_path: str,
    layer_in_file: str,
    display_name: str,
    group: QgsLayerTreeGroup,
) -> Optional[QgsVectorLayer]:
    """Construct an OGR vector layer, apply its QML sidecar, and add it to a group.

    The caller can configure the returned layer after this function returns.
    This is deliberately after styling, since loading a style replaces custom
    properties. An empty group is removed when the layer cannot be opened.
    """
    layer_uri = f"{local_file_path}|layername={layer_in_file}"
    layer = QgsVectorLayer(layer_uri, display_name, "ogr")
    if not layer.isValid():
        if not group.children() and isinstance(
            parent := group.parent(), QgsLayerTreeGroup
        ):
            parent.removeChildNode(group)
        return None
    qml_path = Path(local_file_path).parent / get_qml_name_for_layer(layer_in_file)
    if qml_path.exists():
        strip_rana_properties_from_qml(qml_path)
        layer.loadNamedStyle(str(qml_path))
    add_layer_to_group(layer, group)
    return layer


def open_rana_file_vector_layer(
    local_file_path: str,
    layer_name: str,
    parents: list[str],
    ref: RanaFileLayerRef,
) -> Optional[QgsVectorLayer]:
    """Open a single vector layer into the layer panel."""

    group = find_or_create_rana_file_group(parents, ref.project_id)
    layer = open_vector_layer_from_file(
        local_file_path,
        layer_name,
        layer_name,
        group,
    )
    if layer is not None:
        set_rana_refs(layer, ref)
        attach_dirty_tracking(layer)
    return layer


def open_rana_publication_vector_layer(
    local_file_path: str,
    display_name: str,
    parents: list[PathSegment],
    publication_version: int | str,
    ref: RanaPublicationLayerRef,
) -> Optional[QgsVectorLayer]:
    """Open a publication vector layer read-only into its publication group.

    The publication style, if one was downloaded, is applied before the
    metadata is written so the style cannot overwrite it. Returns None, without
    creating any group, when the reference has no layer name to open.
    """
    if not ref.layer_in_file:
        return None
    group = find_or_create_publication_groups(
        parents, ref.project_id, ref.publication_id, publication_version
    )
    layer = open_vector_layer_from_file(
        local_file_path,
        ref.layer_in_file,
        display_name,
        group,
    )
    if layer is not None:
        ref.apply_to(layer)
        layer.setReadOnly(True)
    return layer


def open_rana_publication_raster(
    local_file_path: str,
    display_name: str,
    parents: list[PathSegment],
    publication_version: int | str,
    ref: RanaPublicationLayerRef,
) -> Optional[QgsRasterLayer]:
    """Open a publication raster into its publication group.

    The publication style sidecar, if one was downloaded, is applied before the
    metadata is written so the style cannot overwrite it. Rasters have no
    setReadOnly(), so only the metadata is stamped.
    """
    group = find_or_create_publication_groups(
        parents, ref.project_id, ref.publication_id, publication_version
    )
    layer = open_raster_layer_from_file(local_file_path, display_name, group)
    if layer is None:
        return None
    add_layer_to_group(layer, group)
    ref.apply_to(layer)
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
    project_name: str,
    project_id: str,
    local_schematisation: "LocalSchematisation | None",
    revision_number: int,
    wip_replace_requested: bool,
    geopackage_filepath: str | None = None,
    parents: list[str] | None = None,
    group_name: str | None = None,
) -> None:
    """Open a downloaded schematisation in the schematisation editor."""
    communication.clear_message_bar()
    if not local_schematisation:
        communication.log_warn("Unable to load local schematisation")
        return

    assert revision_number in local_schematisation.revisions
    group_parents = parents or [project_name]
    # Pre-create the hierarchy because the editor creates groups by name only.
    # The canonical leaf name is passed separately; Rana still adopts the
    # hierarchy to attach its metadata.
    project = QgsProject.instance()
    assert project is not None
    schematisation_id = (
        local_schematisation.id
        if hasattr(local_schematisation, "id")
        else local_schematisation.schematisation_id
    )
    group_name = load_local_schematisation(
        communication,
        local_schematisation=local_schematisation.wip_revision
        if wip_replace_requested
        else local_schematisation.revisions[revision_number],
        action=BuildOptionActions.DOWNLOADED,
        custom_geopackage_filepath=geopackage_filepath,
        parents=group_parents,
        group_name=group_name,
    )
    revision = (
        local_schematisation.wip_revision
        if wip_replace_requested
        else local_schematisation.revisions[revision_number]
    )
    if group_name is not None:
        group = find_or_create_rana_file_group(group_parents + [group_name], project_id)
        group.setCustomProperty(_GROUP_SCHEMATISATION_ID_KEY, schematisation_id)
        group.setCustomProperty(_GROUP_REVISION_NUMBER_KEY, revision_number)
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
