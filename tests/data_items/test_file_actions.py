import pytest

from rana_qgis_plugin.data_items.rana_actions import (
    RanaAction,
    get_file_actions,
    get_folder_actions,
)


@pytest.mark.parametrize(
    "data_type, expected",
    [
        (
            "vector",
            [
                RanaAction.VIEW_FILE_INFO,
                RanaAction.VERSION_HISTORY,
                RanaAction.OPEN_IN_QGIS,
                RanaAction.OPEN_IN_BROWSER,
                RanaAction.RENAME,
                RanaAction.DELETE,
            ],
        ),
        (
            "scenario",
            [
                RanaAction.VIEW_FILE_INFO,
                RanaAction.VERSION_HISTORY,
                RanaAction.OPEN_IN_QGIS,
                RanaAction.OPEN_WMS,
                RanaAction.RENAME,
                RanaAction.DELETE,
            ],
        ),
        (
            "threedi_schematisation",
            [
                RanaAction.VIEW_FILE_INFO,
                RanaAction.VERSION_HISTORY,
                RanaAction.START_SIMULATION,
                RanaAction.SAVE_LOCAL_REVISION,
                RanaAction.OPEN_IN_QGIS,
                RanaAction.OPEN_IN_BROWSER,
                RanaAction.RENAME,
                RanaAction.DELETE,
            ],
        ),
        (
            "other",
            [
                RanaAction.VIEW_FILE_INFO,
                RanaAction.VERSION_HISTORY,
                RanaAction.OPEN_IN_BROWSER,
                RanaAction.RENAME,
                RanaAction.DELETE,
            ],
        ),
    ],
)
def test_get_file_actions(data_type, expected):
    assert get_file_actions(data_type) == expected


def test_get_folder_actions_root():
    root_actions = get_folder_actions(is_root=True)
    assert RanaAction.ADD_SCHEMATISATION in root_actions
    assert RanaAction.DELETE not in root_actions
    assert RanaAction.RENAME not in root_actions
    assert RanaAction.OPEN_WMS not in root_actions


def test_get_folder_actions_non_root():
    non_root_actions = get_folder_actions(is_root=False)
    assert RanaAction.ADD_SCHEMATISATION in non_root_actions
    assert RanaAction.DELETE in non_root_actions
    assert RanaAction.RENAME in non_root_actions
    assert RanaAction.OPEN_WMS not in non_root_actions
