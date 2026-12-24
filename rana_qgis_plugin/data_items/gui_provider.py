"""Multi-select gating logic for Rana Browser context menus."""

from __future__ import annotations

from enum import Enum
from typing import Iterable, Optional, Sequence

from qgis.core import QgsDataItem
from qgis.gui import QgsDataItemGuiContext, QgsDataItemGuiProvider
from qgis.PyQt.QtWidgets import QAction, QMenu

from rana_qgis_plugin.data_items.file_items import (
    RanaFileDataItem,
    RanaFileFolderDataItem,
    RanaFileLayerDataItem,
    RanaFilesDataItem,
)
from rana_qgis_plugin.data_items.project_item import RanaProjectDataItem
from rana_qgis_plugin.data_items.publication_items import (
    RanaPublicationDataItem,
    RanaPublicationFolderDataItem,
    RanaPublicationLayerDataItem,
    confirm_and_refresh_stale_publications,
    open_publication_items_when_populated,
)
from rana_qgis_plugin.data_items.rana_actions import RanaAction
from rana_qgis_plugin.data_items.table_item import RanaTableDataItem
from rana_qgis_plugin.utils.data_models import (
    OpenFileRequest,
    OpenFolderRequest,
    OpenScenarioRequest,
    OpenScenarioWmsRequest,
    OpenSchematisationRequest,
    OpenVectorFileRequest,
    VectorLayerRef,
    VectorTableRef,
)

# Actions permitted for a valid multi-select (files/folders/layers, no root)
MULTI_SELECT_ACTIONS: list[RanaAction] = [
    RanaAction.OPEN_IN_QGIS,
    RanaAction.OPEN_WMS,
]


class SelectionKind(Enum):
    SINGLE = "single"
    INVALID_MULTI = "invalid_multi"
    VALID_MULTI = "valid_multi"


def classify_selection(selected_items: Sequence[QgsDataItem]) -> SelectionKind:
    """Classify a Browser selection for context-menu gating purposes.

    projects and the files-root item cannot be part of a valid multi-select;
    files/folders/layers can.
    """
    if len(selected_items) <= 1:
        return SelectionKind.SINGLE
    if any(isinstance(item, RanaProjectDataItem) for item in selected_items):
        return SelectionKind.INVALID_MULTI
    if any(isinstance(item, RanaFilesDataItem) for item in selected_items):
        return SelectionKind.INVALID_MULTI
    publication_items = (
        RanaPublicationDataItem,
        RanaPublicationFolderDataItem,
        RanaPublicationLayerDataItem,
    )
    if any(isinstance(item, publication_items) for item in selected_items):
        return (
            SelectionKind.VALID_MULTI
            if all(isinstance(item, publication_items) for item in selected_items)
            else SelectionKind.INVALID_MULTI
        )
    if all(
        isinstance(
            item,
            (
                RanaFileFolderDataItem,
                RanaFileDataItem,
                RanaFileLayerDataItem,
                RanaTableDataItem,
            ),
        )
        for item in selected_items
    ):
        return SelectionKind.VALID_MULTI
    return SelectionKind.INVALID_MULTI


def merge_multi_select_actions(
    primary_actions: Sequence[QAction],
    per_item_action_texts: Sequence[set[str]],
    whitelist: Sequence[RanaAction] = MULTI_SELECT_ACTIONS,
) -> list[QAction]:
    """Return the subset of `primary_actions` valid for a multi-select.

    An action is kept only if its text is present in every selected item's
    own action-text set (intersection — an action must apply to *all*
    selected items, not just some) AND its text is in the multi-select
    whitelist. `primary_actions` are the real, connected QAction objects
    from the item the context menu was invoked on, so surviving actions
    keep their existing handlers rather than being fabricated.
    """
    common_texts = (
        set.intersection(*per_item_action_texts) if per_item_action_texts else set()
    )
    whitelist_texts = {action.value for action in whitelist}
    allowed_texts = common_texts & whitelist_texts
    return [action for action in primary_actions if action.text() in allowed_texts]


class RanaDataItemGuiProvider(QgsDataItemGuiProvider):
    """Gates Rana Browser context menus for multi-select safety.

    For 0-1 selected items: no-op (per-item actions() stand).
    For invalid multi-select: clears the menu.
    For valid multi-select: keeps only whitelisted actions common to all
    items, replacing OPEN_IN_QGIS with a batch handler that resolves
    the full selection.
    """

    def name(self) -> str:
        return "rana_multi_select_gating"

    def populateContextMenu(
        self,
        item: Optional[QgsDataItem],
        menu: Optional[QMenu],
        selectedItems: Iterable[QgsDataItem],
        context: QgsDataItemGuiContext,
    ) -> None:
        if menu is None:
            return
        selected = list(selectedItems)
        kind = classify_selection(selected)
        if kind is SelectionKind.SINGLE:
            return
        if kind is SelectionKind.INVALID_MULTI:
            menu.clear()
            return

        all_publications_selected = all(
            isinstance(selected_item, RanaPublicationDataItem)
            for selected_item in selected
        )
        # Layers whose file is missing can't be opened; ignore them rather than
        # letting their empty action set blank the menu for the whole selection.
        selected = [
            selected_item
            for selected_item in selected
            if not (
                isinstance(selected_item, RanaPublicationLayerDataItem)
                and selected_item.file is None
            )
        ]
        if not selected:
            menu.clear()
            return

        actions_by_item = [
            (selected_item, selected_item.actions(menu)) for selected_item in selected
        ]
        primary_item_actions = next(
            (actions for candidate, actions in actions_by_item if candidate is item),
            actions_by_item[0][1] if actions_by_item else [],
        )
        per_item_action_texts = [
            {action.text() for action in actions} for _, actions in actions_by_item
        ]
        whitelist = MULTI_SELECT_ACTIONS
        if all_publications_selected:
            whitelist = [*MULTI_SELECT_ACTIONS, RanaAction.REFRESH]
        allowed_actions = merge_multi_select_actions(
            primary_item_actions, per_item_action_texts, whitelist
        )

        menu.clear()
        for action in allowed_actions:
            if action.text() == RanaAction.OPEN_IN_QGIS.value:
                batch_action = QAction(RanaAction.OPEN_IN_QGIS.value, menu)
                batch_action.setIcon(RanaAction.OPEN_IN_QGIS.icon)
                batch_action.triggered.connect(
                    lambda: RanaDataItemGuiProvider.open_selected_items(selected)
                )
                menu.addAction(batch_action)
            elif action.text() == RanaAction.OPEN_WMS.value:
                batch_action = QAction(RanaAction.OPEN_WMS.value, menu)
                batch_action.setIcon(RanaAction.OPEN_WMS.icon)
                batch_action.triggered.connect(
                    lambda: RanaDataItemGuiProvider.open_selected_wms(selected)
                )
                menu.addAction(batch_action)
            elif action.text() == RanaAction.REFRESH.value:
                batch_action = QAction(RanaAction.REFRESH.value, menu)
                batch_action.setIcon(RanaAction.REFRESH.icon)
                batch_action.setEnabled(action.isEnabled())
                publications = [
                    item
                    for item in selected
                    if isinstance(item, RanaPublicationDataItem)
                ]
                batch_action.triggered.connect(
                    lambda: confirm_and_refresh_stale_publications(publications)
                )
                menu.addAction(batch_action)
            else:
                menu.addAction(action)

    @staticmethod
    def open_selected_items(items: Sequence[QgsDataItem]) -> None:
        """Build open requests from the selection and delegate to the loader."""
        requests: list[
            OpenFileRequest
            | OpenSchematisationRequest
            | OpenScenarioRequest
            | OpenVectorFileRequest
            | OpenFolderRequest
        ] = []
        loader = None

        vector_files: dict[tuple[str, str], tuple[dict, dict]] = {}
        vector_children: dict[
            tuple[str, str], list[VectorLayerRef | VectorTableRef]
        ] = {}
        for item in items:
            if isinstance(item, (RanaFileLayerDataItem, RanaTableDataItem)):
                parent = item.parent()
                if isinstance(parent, RanaFileDataItem):
                    key = (parent.project["id"], parent.file_item["id"])
                    child: VectorLayerRef | VectorTableRef
                    if isinstance(item, RanaFileLayerDataItem):
                        child = VectorLayerRef(name=item.name(), id=item.layer_id)
                    else:
                        child = VectorTableRef(name=item.table_id, id=item.table_id)
                    if key not in vector_children:
                        vector_files[key] = (parent.project, parent.file_item)
                        vector_children[key] = []
                    vector_children[key].append(child)
                    loader = loader or item.loader
            elif isinstance(item, RanaFileDataItem):
                if item.data_type in (
                    "vector",
                    "raster",
                    "threedi_schematisation",
                    "scenario",
                ):
                    request_type = (
                        OpenSchematisationRequest
                        if item.data_type == "threedi_schematisation"
                        else OpenScenarioRequest
                        if item.data_type == "scenario"
                        else OpenFileRequest
                    )
                    requests.append(
                        request_type(project=item.project, file_item=item.file_item)
                    )
                    loader = loader or item.loader
            elif isinstance(item, RanaFileFolderDataItem):
                requests.append(
                    OpenFolderRequest(
                        project=item.project, folder_path=item.folder_path
                    )
                )
                loader = loader or item.loader

        for key, children in vector_children.items():
            project, file_item = vector_files[key]
            requests.append(
                OpenVectorFileRequest(
                    project=project,
                    file_item=file_item,
                    children=tuple(children),
                )
            )
        if requests and loader is not None:
            loader.open_items(requests)

        publication_items = [
            item
            for item in items
            if isinstance(
                item,
                (
                    RanaPublicationDataItem,
                    RanaPublicationFolderDataItem,
                    RanaPublicationLayerDataItem,
                ),
            )
        ]
        if publication_items:
            open_publication_items_when_populated(
                publication_items[0].loader, publication_items
            )

    @staticmethod
    def open_selected_wms(items: Sequence[QgsDataItem]) -> None:
        """Open WMS layers for the selected scenario files."""
        requests = []
        loader = None
        for item in items:
            if isinstance(item, RanaFileDataItem) and item.data_type == "scenario":
                requests.append(
                    OpenScenarioWmsRequest(
                        project=item.project,
                        file_item=item.file_item,
                    )
                )
                loader = loader or item.loader
        if requests and loader is not None:
            loader.open_scenario_wms_batch(requests)
