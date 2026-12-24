"""Rana publication data items for the QGIS Browser."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, cast

from qgis.core import (
    Qgis,
    QgsDataItem,
    QgsErrorItem,
    QgsProject,
)
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QIcon
from qgis.PyQt.QtWidgets import QAction

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.communication import resolve_parent
from rana_qgis_plugin.data_items.rana_actions import RanaAction
from rana_qgis_plugin.icons import (
    dir_icon,
    publications_icon,
    publications_update_icon,
)
from rana_qgis_plugin.layer_management.layer_manager import (
    find_opened_publication_layers,
    opened_publication_version,
    opened_publication_versions,
    remove_publication_groups,
)
from rana_qgis_plugin.network_manager import NetworkUnavailableError
from rana_qgis_plugin.utils.api import (
    RanaFetchError,
    get_latest_publication_version_number,
    get_project_publications,
    get_publication_version_details,
    get_publication_version_files,
)
from rana_qgis_plugin.utils.data_models import (
    DataType,
    OpenPublicationLayerRequest,
    PathSegment,
    PublicationOpenKind,
    RanaPublicationFileData,
)
from rana_qgis_plugin.utils.generic import get_file_icon_name
from rana_qgis_plugin.utils.settings import base_url, get_tenant_id
from rana_qgis_plugin.widgets.publication_info_dialog import PublicationInfoDialog

if TYPE_CHECKING:
    from rana_qgis_plugin.loader import Loader


def refresh_publication_scope(scope_item: QgsDataItem) -> None:
    """Refresh a root or "Publications" item, asking before closing open layers.

    Open, outdated publications below the scope are handled first, so their
    dialogs never overlap the Browser merging the refreshed children. The
    scope is then always refreshed, also when the user cancels: cancelling
    only keeps the open layers. Unopened publications are left to the scope
    refresh, which rebuilds only the stale ones via ``equal()``.
    """
    confirm_and_refresh_stale_publications(
        collect_publication_items(scope_item.children()), scoped=True
    )
    scope_item.refresh()


def confirm_and_refresh_stale_publications(
    publications: Sequence[RanaPublicationDataItem], scoped: bool = False
) -> None:
    """Refresh publications, protecting open layers from silent removal.

    ``scoped`` means the publications were collected below a refreshed root or
    "Publications" item rather than selected by the user: unopened ones are
    then left to that scope refresh and no "already up to date" message is
    shown.
    """
    unopened: list[RanaPublicationDataItem] = []
    up_to_date: list[RanaPublicationDataItem] = []
    blocked: list[tuple[RanaPublicationDataItem, list[str]]] = []
    outdated: list[tuple[RanaPublicationDataItem, list]] = []

    for publication_item in publications:
        project_id = publication_item.project["id"]
        publication_id = publication_item.publication["id"]
        layers = find_opened_publication_layers(project_id, publication_id)
        if not layers:
            unopened.append(publication_item)
            continue

        latest_version = publication_item.latest_version
        if latest_version is None or all(
            opened_publication_version(layer) == latest_version for layer in layers
        ):
            up_to_date.append(publication_item)
            continue

        dirty_names = publication_item.loader.unsynced_layer_names(layers)
        if dirty_names:
            blocked.append((publication_item, dirty_names))
        else:
            outdated.append((publication_item, layers))

    if blocked:
        blocked_details = "; ".join(
            f"{item.name()}: {', '.join(names)}" for item, names in blocked
        )
        publications[0].loader.communication.bar_warn(
            "Cannot refresh publications with unsynced layers: " + blocked_details
        )

    to_close: list[tuple[RanaPublicationDataItem, list]] = []
    if outdated:
        communication = outdated[0][0].loader.communication
        if len(outdated) == 1:
            item, layers = outdated[0]
            choice = communication.custom_ask(
                resolve_parent(),
                "Refresh publication",
                f"Refreshing '{item.name()}' will close its open layers. Continue?",
                "Cancel",
                "Continue and close",
            )
            if choice == "Continue and close":
                to_close.append((item, layers))
        else:
            close_all = False
            skip_all = False
            for item, layers in outdated:
                if close_all:
                    to_close.append((item, layers))
                    continue
                if skip_all:
                    continue
                choice = communication.custom_ask(
                    resolve_parent(),
                    "Refresh publications",
                    f"Refreshing '{item.name()}' will close its open layers.",
                    "Skip",
                    "Close",
                    "Close for all",
                    "Skip for all",
                    "Cancel",
                )
                if choice == "Cancel":
                    # Close nothing, including earlier "Close" choices.
                    to_close.clear()
                    break
                if choice == "Close":
                    to_close.append((item, layers))
                elif choice == "Close for all":
                    to_close.append((item, layers))
                    close_all = True
                elif choice == "Skip for all":
                    skip_all = True

    project = QgsProject.instance()
    assert project is not None
    for publication_item, layers in to_close:
        project_id = publication_item.project["id"]
        publication_id = publication_item.publication["id"]
        for layer in layers:
            project.removeMapLayer(layer.id())
        remove_publication_groups(project_id, publication_id)
        publication_item.update_icon()
        publication_item.depopulate()
        publication_item.refresh()

    if scoped:
        return

    for publication_item in unopened:
        publication_item.depopulate()
        publication_item.refresh()

    if len(publications) == 1 and up_to_date:
        publication_item = up_to_date[0]
        publication_item.loader.communication.bar_info(
            f"Publication '{publication_item.name()}' is already up to date"
        )


def publication_open_kind(layer: dict, file: dict) -> PublicationOpenKind | None:
    """Return how a publication layer can be opened, if it can be opened."""
    data_type = file.get("data_type")
    if data_type == "raster":
        return PublicationOpenKind.RASTER
    if not layer.get("layer_in_file"):
        return None
    if data_type == "vector":
        return PublicationOpenKind.VECTOR_LAYER
    if data_type == "scenario":
        return PublicationOpenKind.SCENARIO_WMS
    return None


def has_openable_descendant(item: QgsDataItem) -> bool:
    """Return whether any layer below ``item`` can be opened from the publication."""
    if isinstance(item, RanaPublicationLayerDataItem):
        return item.is_openable()
    return any(has_openable_descendant(child) for child in item.children())


def notify_not_available(loader, action: RanaAction) -> None:
    """Show an info message that a publication action is not available yet."""
    loader.communication.bar_info(f"{action.value} is not available yet")


def collect_publication_leaves(
    items: Sequence[QgsDataItem],
) -> list[RanaPublicationLayerDataItem]:
    """Expand maps and folders into all their layer items, in tree order.

    Each layer appears once, even if it is selected both directly and through
    a selected ancestor.
    """
    leaves: list[RanaPublicationLayerDataItem] = []
    seen: set[int] = set()

    def visit(item: QgsDataItem) -> None:
        if isinstance(item, RanaPublicationLayerDataItem):
            if id(item) not in seen:
                seen.add(id(item))
                leaves.append(item)
            return
        for child in item.children():
            visit(child)

    for item in items:
        visit(item)
    return leaves


def collect_publication_layers(
    items: Sequence[QgsDataItem],
) -> list[RanaPublicationLayerDataItem]:
    """Expand maps and folders into their layer items whose file exists.

    Layers whose file is missing are skipped. Each layer appears once, in
    selection/tree order.
    """
    return [leaf for leaf in collect_publication_leaves(items) if leaf.file is not None]


def collect_publication_items(
    items: Sequence[QgsDataItem],
) -> list[RanaPublicationDataItem]:
    """Return loaded publication items below the supplied Browser items."""
    publications: list[RanaPublicationDataItem] = []

    def visit(item: QgsDataItem) -> None:
        if isinstance(item, RanaPublicationDataItem):
            publications.append(item)
            return
        for child in item.children():
            visit(child)

    for item in items:
        visit(item)
    return publications


def open_publication_items(loader: Loader, items: Sequence[QgsDataItem]) -> None:
    """Open every openable layer under the given publication items.

    The loader receives all layers at once, so it can download each file once.
    Layers that cannot be opened (unsupported type or missing file) are skipped
    and counted in a message to the user.
    """
    leaves = collect_publication_leaves(items)
    openable = [leaf for leaf in leaves if leaf.is_openable()]
    requests = [
        request
        for request in (leaf.open_request() for leaf in openable)
        if request is not None
    ]
    loader.open_publication_layers(requests)
    skipped = len(leaves) - len(openable)
    if skipped:
        loader.communication.bar_info(
            f"Skipped {skipped} layer(s) that cannot be opened from the publication"
        )


def open_publication_items_when_populated(
    loader: Loader, items: Sequence[QgsDataItem]
) -> None:
    """Open the items, first populating any unpopulated publications.

    Populating happens in the background and does not expand the items in the
    Browser. A single batch open runs once every publication is populated.
    Publications that already have an open pending are left to that open.
    """
    to_populate = [
        item
        for item in items
        if isinstance(item, RanaPublicationDataItem)
        and item.state() != Qgis.BrowserItemState.Populated
    ]
    if not to_populate:
        open_publication_items(loader, items)
        return
    to_populate = [item for item in to_populate if not item.open_pending]
    if not to_populate:
        return
    waiting = set(map(id, to_populate))

    def watch(item: RanaPublicationDataItem) -> None:
        def on_state_changed(_item, _old_state) -> None:
            if item.state() != Qgis.BrowserItemState.Populated:
                return
            item.stateChanged.disconnect(on_state_changed)
            item.open_pending = False
            waiting.discard(id(item))
            if not waiting:
                open_publication_items(loader, items)

        item.open_pending = True
        item.stateChanged.connect(on_state_changed)
        item.populate()

    for item in to_populate:
        watch(item)


class RanaPublicationLayerDataItem(QgsDataItem):
    """Leaf item for a layer in a publication map or folder."""

    def __init__(
        self,
        parent: QgsDataItem,
        loader: Loader,
        layer: dict,
        file: dict | None,
        path: str,
        publication: RanaPublicationDataItem,
        parent_segments: list[PathSegment],
        layer_segment: PathSegment,
    ):
        self.loader = loader
        self.layer = layer
        self.file = file
        self.publication = publication
        self.parent_segments = parent_segments
        self.layer_segment = layer_segment
        super().__init__(
            Qgis.BrowserItemType.Custom, parent, layer["name"], path, "Rana"
        )
        self.setState(Qgis.BrowserItemState.Populated)
        if file is None:
            self.setIconName("mIconWarning.svg")
            self.setToolTip("File not found")
        else:
            self.setIconName(get_file_icon_name(file["data_type"]))

    def is_openable(self) -> bool:
        """Return whether this layer can be opened from the publication."""
        return self.file is not None and (
            publication_open_kind(self.layer, self.file) is not None
        )

    def not_openable_message(self) -> str:
        """Explain to the user why this layer cannot be opened."""
        if self.file is None:
            return f"Could not open {self.layer['name']}: file not found."
        return f"Opening {self.file['data_type']} from a publication is not supported"

    def handleDoubleClick(self) -> bool:
        """Open this layer in QGIS through the loader.

        A layer that cannot be opened is reported to the user. True is returned
        either way: the click has been handled, QGIS should not try its own.
        """
        if not self.is_openable():
            self.loader.communication.bar_warn(self.not_openable_message())
            return True
        request = self.open_request()
        if request is not None:
            self.loader.open_publication_layers([request])
        return True

    def open_request(self) -> OpenPublicationLayerRequest | None:
        """Describe opening this layer, or None when that is not possible now."""
        file = self.file
        data_type = DataType.from_value(file["data_type"]) if file else None
        if file is None or data_type is None:
            return None
        publication = self.publication
        if publication.built_version is None:
            self.loader.communication.bar_warn(
                f"Could not open {self.layer['name']}: publication not loaded."
            )
            return None
        return OpenPublicationLayerRequest(
            project=publication.project,
            publication=publication.publication,
            publication_version={
                "publication_id": publication.publication["id"],
                "version": publication.built_version,
            },
            file_data=RanaPublicationFileData(
                file=file,
                data_type=data_type,
                parent_segments=self.parent_segments,
                layer_segment=self.layer_segment,
                display_name=self.layer["name"],
                style_id=(self.layer.get("properties") or {}).get("style_id"),
                layer_in_file=self.layer.get("layer_in_file"),
            ),
            open_kind=publication_open_kind(self.layer, file),
        )

    def actions(self, parent) -> list:
        """Return the Open action, only when the layer's file exists.

        The action is disabled, with an explanatory tooltip, when the file's
        data type cannot be opened from a publication.
        """
        if self.file is None:
            return []
        action = QAction(RanaAction.OPEN_IN_QGIS.value, parent)
        if self.is_openable():
            action.triggered.connect(lambda: self.handleDoubleClick())
        else:
            action.setEnabled(False)
            action.setToolTip(self.not_openable_message())
        return [action]


def publication_sort_key(index: int, name: str) -> str:
    """Return the Browser sort key of a publication item.

    The Browser compares sort keys as text, so the index is zero-padded to keep
    item 10 after item 2 and the items in the order of the publication.
    """
    return f"{index:05d}:{name.lower()}"


def build_layer_items(
    parent: QgsDataItem,
    loader: Loader,
    layers: list[dict],
    files_by_id: dict,
    publication: RanaPublicationDataItem,
    parent_segments: list[PathSegment],
) -> list[QgsDataItem]:
    """Build publication folder and layer children in API order.

    ``parent_segments`` holds the map and folder segments above ``parent``; each
    leaf keeps a copy together with its owning publication. Folder and layer
    keys include their index because siblings can share a name.
    """
    children: list[QgsDataItem] = []
    for index, layer in enumerate(layers):
        name = layer["name"]
        path = f"{parent.path()}/{index}:{QgsDataItem.pathComponent(name)}"
        if layer["type"] == "folder":
            folder = RanaPublicationFolderDataItem(parent, loader, name, path, [])
            for child in build_layer_items(
                folder,
                loader,
                layer["layers"],
                files_by_id,
                publication,
                [*parent_segments, PathSegment(f"{index}:{name}", name)],
            ):
                folder.addChildItem(child)
            children.append(folder)
        elif layer["type"] == "layer":
            children.append(
                RanaPublicationLayerDataItem(
                    parent,
                    loader,
                    layer,
                    files_by_id.get(layer["file_path"]),
                    path,
                    publication,
                    parent_segments,
                    PathSegment(f"{index}:{name}", name),
                )
            )
        else:
            continue
        children[-1].setSortKey(publication_sort_key(index, name))
    return children


class RanaPublicationFolderDataItem(QgsDataItem):
    """Populated publication map or folder containing layer items."""

    def __init__(
        self,
        parent: QgsDataItem,
        loader: Loader,
        display_name: str,
        path: str,
        children: list[QgsDataItem],
        is_map: bool = False,
    ):
        self.loader = loader
        self.is_map = is_map
        self._icon_loaded = False
        super().__init__(
            Qgis.BrowserItemType.Collection, parent, display_name, path, "Rana"
        )
        if is_map:
            self.setIconName("mLayoutItemMap.svg")
        for child in children:
            self.addChildItem(child)
        self.setState(Qgis.BrowserItemState.Populated)

    def icon(self) -> QIcon:
        """Create the folder icon lazily on the GUI thread."""
        if not self.is_map and not self._icon_loaded:
            self.setIcon(dir_icon)
            self._icon_loaded = True
        return super().icon()

    def actions(self, parent) -> list:
        """Return the Open action, enabled when a layer below this item can be opened."""
        action = QAction(RanaAction.OPEN_IN_QGIS.value, parent)
        action.triggered.connect(lambda: open_publication_items(self.loader, [self]))
        action.setEnabled(has_openable_descendant(self))
        return [action]


class RanaPublicationsDataItem(QgsDataItem):
    """Container for the publications belonging to a Rana project."""

    def __init__(
        self,
        parent: QgsDataItem,
        loader: Loader,
        project: dict,
        error_signals: ApiErrorSignals,
    ):
        self.loader = loader
        self.project = project
        self.error_signals = error_signals
        super().__init__(
            Qgis.BrowserItemType.Collection,
            parent,
            "Publications",
            f"{parent.path()}/publications",
            "Rana",
        )
        self.setIcon(publications_icon)
        self.setSortKey("2:publications")
        self.setCapabilitiesV2(
            cast(
                Qgis.BrowserItemCapabilities,
                Qgis.BrowserItemCapability.Fertile
                | Qgis.BrowserItemCapability.Collapse
                | Qgis.BrowserItemCapability.RefreshChildrenWhenItemIsRefreshed,
            )
        )
        # stateChanged(Populated) is emitted on the GUI thread, after QGIS has
        # moved the children there. A direct connection runs the slot in that
        # emitting thread, regardless of which thread made this connection.
        self.stateChanged.connect(  # type: ignore[call-arg]  # stub lacks type arg
            self.on_state_changed, Qt.ConnectionType.DirectConnection
        )

    def on_state_changed(self, _item, _old_state) -> None:
        """Set the publication icons once the children are on the GUI thread.

        ``createChildren()`` runs on a worker thread, where reading the
        project's layers and painting the badge icon are not safe.
        """
        if self.state() != Qgis.BrowserItemState.Populated:
            return
        for child in self.children():
            if isinstance(child, RanaPublicationDataItem):
                child.update_icon()

    def createChildren(self) -> list:
        """Fetch and build the project's publication items."""
        try:
            publications = get_project_publications(self.project["id"])["items"]
        except NetworkUnavailableError:
            self.error_signals.connection_lost.emit()
            return [QgsErrorItem(self, "No connection to Rana", self.path())]
        except RanaFetchError as error:
            self.error_signals.fetch_error_occurred.emit(str(error), True)
            return [QgsErrorItem(self, "Failed to load publications", self.path())]

        children = []
        for publication in sorted(publications, key=lambda item: item["name"].lower()):
            try:
                latest_version = get_latest_publication_version_number(
                    publication["id"]
                )
            except (NetworkUnavailableError, RanaFetchError):
                # Unknown: equal() keeps the existing tree rather than wiping
                # it over a transient error.
                latest_version = None
            children.append(
                RanaPublicationDataItem(
                    self,
                    self.loader,
                    self.project,
                    publication,
                    self.error_signals,
                    latest_version=latest_version,
                )
            )
        return children

    def actions(self, parent) -> list:
        """Return actions for creating and refreshing publications."""
        actions = []
        for action in (RanaAction.CREATE_PUBLICATION, RanaAction.REFRESH):
            q_action = QAction(action.value, parent)
            if action is RanaAction.CREATE_PUBLICATION:
                q_action.triggered.connect(
                    lambda: QDesktopServices.openUrl(QUrl(self.create_url()))
                )
            else:
                q_action.triggered.connect(lambda: refresh_publication_scope(self))
            actions.append(q_action)
        return actions

    def create_url(self) -> str:
        """Return the Rana URL for creating a publication in this project."""
        return (
            f"{base_url()}/{get_tenant_id()}/projects/{self.project.get('slug', '')}"
            "?tab=3&creating=true"
        )


class RanaPublicationDataItem(QgsDataItem):
    """Publication item that eagerly builds its latest published version."""

    def __init__(
        self,
        parent: QgsDataItem,
        loader: Loader,
        project: dict,
        publication: dict,
        error_signals: ApiErrorSignals,
        latest_version: int | None = None,
    ):
        self.loader = loader
        self.project = project
        self.publication = publication
        self.error_signals = error_signals
        self.built_version: int | None = None
        self.open_pending = False
        # Newest version known when this item was created (None = unknown).
        self.latest_version = latest_version
        super().__init__(
            Qgis.BrowserItemType.Collection,
            parent,
            publication["name"],
            f"{parent.path()}/{publication['id']}",
            "Rana",
        )
        self.setIcon(publications_icon)
        self.setCapabilitiesV2(
            cast(
                Qgis.BrowserItemCapabilities,
                Qgis.BrowserItemCapability.Fertile
                | Qgis.BrowserItemCapability.Collapse,
            )
        )
        self.loader.publication_version_synced.connect(
            self.on_version_synced, Qt.ConnectionType.DirectConnection
        )

    def on_version_synced(
        self,
        publication_id: str,
        opened_version: int,
        version: int,
        style_ids_by_node_path: dict,
    ) -> None:
        """Patch cached style ids and the built version after our own sync.

        No network call: the posted version only changed styles on the layers
        in ``style_ids_by_node_path``, so the already-built leaves can be
        patched in place instead of rebuilding the whole subtree.

        The patch is only safe when the item is populated and was built from
        ``opened_version``, the base the sync copied. Otherwise the item is left
        untouched: a populating item may attach children built from an older
        version, and an item built from another version (e.g. after an
        overwrite) would be relabelled with content that does not match. The
        next parent refresh then rebuilds it via ``equal()`` and
        ``is_stale_against()``, because ``latest_version`` differs from
        ``built_version``.

        Connected with a direct connection: the Browser populates publication
        items on a worker thread (``NetworkSources`` capability), which has no
        running event loop, so a queued connection would never be delivered.
        """
        if publication_id != self.publication["id"]:
            return
        if self.state() != Qgis.BrowserItemState.Populated:
            return
        if self.built_version != opened_version:
            return
        for leaf in collect_publication_leaves(self.children()):
            node_path = "/".join(
                segment.key for segment in [*leaf.parent_segments, leaf.layer_segment]
            )
            style_id = style_ids_by_node_path.get(node_path)
            if style_id is not None:
                leaf.layer.setdefault("properties", {})["style_id"] = style_id
        self.built_version = version
        self.latest_version = version
        self.update_icon()

    def equal(self, other: QgsDataItem | None) -> bool:
        """Keep a publication unless its built content is stale.

        QGIS calls ``equal()`` in both directions during a refresh: first
        ``fresh.equal(existing)`` to decide which existing children to remove,
        then ``existing.equal(fresh)`` to decide which fresh children to add.
        The staleness check is therefore symmetric: only an already built item
        can be stale, and it is compared against the other item's
        ``latest_version``. No network calls happen here (``equal()`` runs on
        the GUI thread); ``latest_version`` is fetched in
        ``RanaPublicationsDataItem.createChildren()``.

        A name-only change is applied to ``other``. In the removal pass that is
        the kept item; in the add pass it is a fresh item that is discarded
        anyway.
        """
        if not isinstance(other, RanaPublicationDataItem):
            return False
        if not super().equal(other):
            return False
        if self.is_stale_against(other) or other.is_stale_against(self):
            return False
        if other.publication.get("name") != self.publication.get("name"):
            other.setName(self.publication["name"])
        other.publication = self.publication
        if self.latest_version is not None:
            other.latest_version = self.latest_version
        other.update_icon()
        return True

    def is_stale_against(self, fresh: RanaPublicationDataItem) -> bool:
        """Return whether this built item is out of date versus ``fresh``."""
        if opened_publication_versions(self.project["id"], self.publication["id"]):
            return False
        if self.state() != Qgis.BrowserItemState.Populated:
            return False
        if self.built_version is None:
            # The last build failed (including a missing version); retry
            # rather than keep a stale error item.
            return True
        if fresh.latest_version is None:
            # Unknown: don't wipe a working tree over a transient fetch error.
            return False
        return fresh.latest_version != self.built_version

    def is_outdated(self) -> bool | None:
        """Return whether an opened publication has a newer known version."""
        versions = opened_publication_versions(
            self.project["id"], self.publication["id"]
        )
        if not versions or self.latest_version is None:
            return None
        return any(version != self.latest_version for version in versions)

    def update_icon(self) -> None:
        """Update the publication icon to reflect opened version freshness."""
        icon = (
            publications_update_icon()
            if self.is_outdated() is True
            else publications_icon
        )
        self.setIcon(icon)
        self.updateIcon()

    def createChildren(self) -> list:
        """Fetch the latest version and build its map subtrees."""
        publication_id = self.publication["id"]
        try:
            version = get_publication_version_details(publication_id, latest=True)
        except NetworkUnavailableError:
            self.error_signals.connection_lost.emit()
            return [QgsErrorItem(self, "No connection to Rana", self.path())]
        except RanaFetchError as error:
            if error.status_code == 404:
                return []
            self.error_signals.fetch_error_occurred.emit(str(error), True)
            return [QgsErrorItem(self, "Failed to load publication", self.path())]

        try:
            files = get_publication_version_files(publication_id, version["version"])
        except NetworkUnavailableError:
            self.error_signals.connection_lost.emit()
            return [QgsErrorItem(self, "No connection to Rana", self.path())]
        except RanaFetchError as error:
            self.error_signals.fetch_error_occurred.emit(str(error), True)
            return [QgsErrorItem(self, "Failed to load publication", self.path())]

        files_by_id = {
            item["file"]["id"]: {**item["file"], "ref": item["ref"]}
            for item in files["items"]
        }
        maps = []
        for index, map_data in enumerate(version["maps"]):
            map_key = f"{index}:{map_data['name']}"
            map_path_key = f"{index}:{QgsDataItem.pathComponent(map_data['name'])}"
            map_item = RanaPublicationFolderDataItem(
                self,
                self.loader,
                map_data["name"],
                f"{self.path()}/{map_path_key}",
                [],
                is_map=True,
            )
            for child in build_layer_items(
                map_item,
                self.loader,
                map_data["layers"],
                files_by_id,
                self,
                [PathSegment(map_key, map_data["name"])],
            ):
                map_item.addChildItem(child)
            map_item.setSortKey(publication_sort_key(index, map_data["name"]))
            maps.append(map_item)
        self.built_version = version["version"]
        return maps

    def actions(self, parent) -> list:
        """Return the publication context-menu actions."""
        actions = []
        for action in (
            RanaAction.PUBLICATION_INFO,
            RanaAction.OPEN_IN_BROWSER,
            RanaAction.OPEN_IN_QGIS,
            RanaAction.REFRESH,
        ):
            q_action = QAction(action.value, parent)
            if action is RanaAction.OPEN_IN_BROWSER:
                q_action.triggered.connect(
                    lambda: QDesktopServices.openUrl(QUrl(self.web_url()))
                )
            elif action is RanaAction.OPEN_IN_QGIS:
                q_action.triggered.connect(lambda: self.open_all_layers())
                # Unfetched children cannot be judged yet; bulk open fetches them.
                q_action.setEnabled(
                    self.state() != Qgis.BrowserItemState.Populated
                    or has_openable_descendant(self)
                )
            elif action is RanaAction.REFRESH:
                q_action.triggered.connect(
                    lambda: confirm_and_refresh_stale_publications([self])
                )
            elif action is RanaAction.PUBLICATION_INFO:
                q_action.triggered.connect(
                    lambda checked=False: self.show_publication_info()
                )
            else:
                q_action.triggered.connect(
                    lambda checked=False, action=action: notify_not_available(
                        self.loader, action
                    )
                )
            actions.append(q_action)
        return actions

    def show_publication_info(self) -> None:
        """Open the publication information dialog."""
        PublicationInfoDialog(
            self.publication,
            self.project,
            self.error_signals,
            self.loader,
            resolve_parent(),
        ).exec()

    def open_all_layers(self) -> None:
        """Open every layer in the publication, populating it first if needed.

        Populating happens in the background and does not expand the item in
        the Browser; the open runs once the item reaches the Populated state.
        """
        open_publication_items_when_populated(self.loader, [self])

    def web_url(self) -> str:
        """Return the web URL for viewing this publication in Rana."""
        tenant = get_tenant_id()
        slug = self.project.get("slug", "")
        return (
            f"{base_url()}/{tenant}/projects/{slug}"
            f"?tab=3&publication={self.publication['id']}"
        )
