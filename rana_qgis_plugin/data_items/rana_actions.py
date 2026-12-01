"""Context-menu actions for Rana file Browser items."""

from enum import Enum

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

import rana_qgis_plugin.icons as icons


class RanaAction(Enum):
    OPEN_IN_QGIS = "Open"
    OPEN_WMS = "Open WMS in QGIS"
    OPEN_IN_BROWSER = "Open in Rana (web)"
    RENAME = "Rename"
    DELETE = "Delete"
    REFRESH = "Refresh"
    CREATE_DIRECTORY = "Create folder"
    UPLOAD_FILES = "Upload file(s)"
    ADD_SCHEMATISATION = "Add schematisation"
    VERSION_HISTORY = "Version history"
    VIEW_FILE_INFO = "View file info"
    START_SIMULATION = "Start simulation"
    SAVE_LOCAL_REVISION = "Save local revision"
    CREATE_PUBLICATION = "Create publication"
    PUBLICATION_INFO = "Publication info"
    OPEN_ALL_MAPS = "Open all maps"
    OPEN_ALL = "Open all"

    @property
    def icon(self) -> QIcon:
        return _ICONS.get(self, QIcon())


_ICONS = {
    RanaAction.OPEN_IN_QGIS: icons.download_icon,
    RanaAction.OPEN_WMS: icons.wms_icon,
    RanaAction.OPEN_IN_BROWSER: icons.link_icon,
    RanaAction.RENAME: icons.edit_icon,
    RanaAction.DELETE: icons.trash_icon,
    RanaAction.REFRESH: icons.refresh_icon,
    RanaAction.CREATE_DIRECTORY: icons.add_icon,
    RanaAction.UPLOAD_FILES: icons.upload_icon,
    RanaAction.VERSION_HISTORY: icons.history_icon,
    RanaAction.ADD_SCHEMATISATION: icons.add_icon,
    RanaAction.START_SIMULATION: icons.settings_icon,
    RanaAction.SAVE_LOCAL_REVISION: icons.upload_icon,
}

_TOOLTIPS = {
    RanaAction.OPEN_WMS: "Retrieve WMS URL and open layer in QGIS",
    RanaAction.OPEN_IN_BROWSER: "Open file in Rana web viewer",
    RanaAction.CREATE_DIRECTORY: "Create a new folder",
    RanaAction.UPLOAD_FILES: "Upload files to this location",
    RanaAction.ADD_SCHEMATISATION: "Add a schematisation to this location",
    RanaAction.VERSION_HISTORY: "View file version history",
    RanaAction.VIEW_FILE_INFO: "View file metadata",
    RanaAction.START_SIMULATION: "Start a simulation using the latest revision",
    RanaAction.SAVE_LOCAL_REVISION: "Save the current work in progress as a new revision",
}


def get_action_tooltip(action: RanaAction) -> str:
    """Return the tooltip for an action, or an empty string."""
    return _TOOLTIPS.get(action, "")


def create_separator(parent) -> QAction:
    """Create a separator action for a QGIS Browser context menu."""
    separator = QAction(parent)
    separator.setSeparator(True)
    return separator


def get_file_actions(data_type: str) -> list[RanaAction]:
    """Return the unconnected actions for a file data type."""
    if data_type in {"vector", "raster", "threedi_schematisation"}:
        actions = [RanaAction.OPEN_IN_QGIS, RanaAction.OPEN_IN_BROWSER]
    elif data_type == "scenario":
        actions = [RanaAction.OPEN_IN_QGIS, RanaAction.OPEN_WMS]
    else:
        actions = [RanaAction.OPEN_IN_BROWSER] if data_type == "other" else []
    if data_type == "threedi_schematisation":
        actions[0:0] = [
            RanaAction.START_SIMULATION,
            RanaAction.SAVE_LOCAL_REVISION,
        ]
    return (
        [RanaAction.VIEW_FILE_INFO, RanaAction.VERSION_HISTORY]
        + actions
        + [RanaAction.RENAME, RanaAction.DELETE]
    )


def get_folder_actions(is_root: bool = False) -> list[RanaAction]:
    """Return the unconnected actions for a folder."""
    actions = [
        RanaAction.OPEN_IN_QGIS,
        RanaAction.REFRESH,
        RanaAction.CREATE_DIRECTORY,
        RanaAction.UPLOAD_FILES,
        RanaAction.ADD_SCHEMATISATION,
        RanaAction.VERSION_HISTORY,
        RanaAction.OPEN_IN_BROWSER,
    ]
    return actions if is_root else actions + [RanaAction.RENAME, RanaAction.DELETE]
