import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from qgis.core import QgsApplication, QgsSettings

from rana_qgis_plugin.constant import RANA_MODELS_DIR_NAME, RANA_PROJECTS_DIR_NAME
from rana_qgis_plugin.utils.settings import (
    auto_add_projects,
    base_url,
    get_advanced_settings,
    get_hidden_projects,
    get_project_visibility,
    hcc_working_dir,
    hide_project,
    rana_cache_dir,
    rana_open_cache_dir,
    rana_root_dir,
    read_hidden_projects,
    set_auto_add_projects,
    set_base_url,
    set_hidden_projects,
    set_project_visibility,
    set_rana_open_cache_dir,
    set_rana_root_dir,
    simulation_cache_dir,
    stamp_new_projects,
    sync_legacy_working_dir,
    unhide_project,
)

BASE_URL = "https://www.ranawaterintelligence.com"
TENANT = "tenant-uuid-123"
OTHER_TENANT = "tenant-uuid-456"
OTHER_BASE = "https://staging.rana.com"


@pytest.fixture(scope="function")
def settings():
    settings = QgsSettings()
    rana_keys = [key for key in settings.allKeys() if key.startswith("Rana/")]
    for key in rana_keys:
        print(f"Removing key: {key}")
        settings.remove(key)
    return settings


def test_rana_open_cache_dir_default(settings):
    assert rana_open_cache_dir() == str(Path(tempfile.gettempdir()) / "rana_downloads")


def test_set_rana_open_cache_dir(settings):
    custom_dir = "/tmp/custom-rana-open"
    set_rana_open_cache_dir(custom_dir)
    assert rana_open_cache_dir() == custom_dir


def test_simulation_cache_dir_uses_qgis_profile_directory():
    expected = Path(QgsApplication.qgisSettingsDirPath()) / "rana" / "simulation_cache"

    assert simulation_cache_dir() == expected


def test_rana_root_dir_default(settings):
    assert rana_root_dir() == str(Path.home() / "Rana")


def test_set_rana_root_dir(settings, tmp_path):
    set_rana_root_dir(str(tmp_path))

    assert rana_root_dir() == str(tmp_path)


def test_derived_storage_directories_are_created(settings, tmp_path):
    set_rana_root_dir(str(tmp_path))

    assert hcc_working_dir() == str(tmp_path / RANA_MODELS_DIR_NAME)
    assert rana_cache_dir() == str(tmp_path / RANA_PROJECTS_DIR_NAME)
    assert (tmp_path / RANA_MODELS_DIR_NAME).is_dir()
    assert (tmp_path / RANA_PROJECTS_DIR_NAME).is_dir()


def test_set_rana_root_dir_syncs_legacy_working_dir(settings, tmp_path):
    settings.remove("threedi/working_dir")
    set_rana_root_dir(str(tmp_path))

    assert settings.value("threedi/working_dir") == str(tmp_path / RANA_MODELS_DIR_NAME)


@pytest.mark.parametrize("overwrite", [True, False])
@pytest.mark.parametrize("has_value", [True, False])
def test_sync_legacy_working_dire(settings, tmp_path, overwrite, has_value):
    set_rana_root_dir(str(tmp_path))
    if has_value:
        settings.setValue("threedi/working_dir", "custom-value")
    else:
        settings.remove("threedi/working_dir")
    if overwrite or not has_value:
        expected_value = hcc_working_dir()
    else:
        expected_value = "custom-value"
    sync_legacy_working_dir(overwrite=overwrite)
    assert settings.value("threedi/working_dir") == expected_value


@pytest.mark.parametrize(
    "hcc_url_value,excepthook_value,expected_dict",
    [
        (None, None, {}),
        (
            "https://dev-3di-api.example.com",
            None,
            {"hcc_url": "https://dev-3di-api.example.com"},
        ),
        (None, "true", {"use_plugin_excepthook": "true"}),
        (
            "https://dev-3di-api.example.com",
            "true",
            {
                "hcc_url": "https://dev-3di-api.example.com",
                "use_plugin_excepthook": "true",
            },
        ),
        ("", None, {}),
        (None, "", {}),
        ("", "", {}),
    ],
    ids=[
        "both_empty",
        "only_hcc_url",
        "only_excepthook",
        "both_set",
        "hcc_url_empty",
        "excepthook_empty",
        "both_empty_strings",
    ],
)
def test_get_advanced_settings(
    settings, hcc_url_value, excepthook_value, expected_dict
):
    if hcc_url_value:
        settings.setValue("Rana/hcc_url", hcc_url_value)
    if excepthook_value:
        settings.setValue("Rana/use_plugin_excepthook", excepthook_value)
    result = get_advanced_settings()
    assert result == expected_dict


@pytest.mark.parametrize(
    "input_url,expected_stored",
    [
        ("https://example.com", "https://example.com"),
        ("https://example.com/", "https://example.com"),
        ("https://example.com///", "https://example.com"),
    ],
    ids=["no_slash", "trailing_slash", "multiple_trailing_slashes"],
)
def test_set_base_url_strips_trailing_slash(input_url, expected_stored):
    set_base_url(input_url)
    assert base_url() == expected_stored


@pytest.fixture()
def hidden_file(tmp_path):
    """Patch hidden_projects_file() to use a temp path."""
    rana_dir = tmp_path / "rana"
    rana_dir.mkdir()
    path = rana_dir / "hidden_projects.json"
    with patch(
        "rana_qgis_plugin.utils.settings.hidden_projects_file",
        return_value=path,
    ):
        yield path


def test_read_hidden_projects_missing_file(hidden_file):
    assert read_hidden_projects() == {}


def test_read_hidden_projects_unset(hidden_file):
    assert read_hidden_projects() == {}


@pytest.mark.parametrize(
    "json_str,expected",
    [
        ('{"valid": ["project-1"]}', {"valid": ["project-1"]}),
        ('"{invalid"', {}),
        (
            '{"valid": ["project-1"], "not-a-list": "project-2", "mixed": [1]}',
            {"valid": ["project-1"]},
        ),
    ],
)
def test_read_hidden_projects_malformed(hidden_file, json_str, expected):
    hidden_file.write_text(json_str, encoding="utf-8")
    assert read_hidden_projects() == expected


def test_invalid_hidden_projects_data_is_ignored(hidden_file):
    hidden_file.write_text(
        '{"valid": ["project-1"], "not-a-list": "project-2", "mixed": [1]}',
        encoding="utf-8",
    )
    assert read_hidden_projects() == {"valid": ["project-1"]}


def test_get_hidden_projects_missing_file(hidden_file):
    assert get_hidden_projects(BASE_URL, TENANT) == set()


def test_get_hidden_projects_unset(hidden_file):
    assert get_hidden_projects(BASE_URL, TENANT) == set()


def test_get_hidden_projects(hidden_file):
    hidden_file.write_text(
        f'{{"{BASE_URL}|{TENANT}": ["project-1", "project-2"]}}', encoding="utf-8"
    )
    assert get_hidden_projects(BASE_URL, TENANT) == {"project-1", "project-2"}


def test_set_hidden_projects_recovers_from_malformed_file(hidden_file):
    hidden_file.write_text("{invalid", encoding="utf-8")
    set_hidden_projects(BASE_URL, TENANT, {"project-1"})
    assert get_hidden_projects(BASE_URL, TENANT) == {"project-1"}


def test_set_hidden_projects_removes_empty_scope(hidden_file):
    set_hidden_projects(BASE_URL, TENANT, {"project-1"})
    set_hidden_projects(BASE_URL, TENANT, set())
    assert get_hidden_projects(BASE_URL, TENANT) == set()


def test_set_hidden_projects(hidden_file):
    set_hidden_projects(BASE_URL, TENANT, {"project-1", "project-2"})
    assert (
        hidden_file.read_text(encoding="utf-8")
        == f'{{"{BASE_URL}|{TENANT}": ["project-1", "project-2"]}}'
    )


def test_scopes_are_independent(hidden_file):
    set_hidden_projects(BASE_URL, TENANT, {"proj-a"})
    set_hidden_projects(BASE_URL, OTHER_TENANT, {"proj-b"})
    set_hidden_projects(OTHER_BASE, TENANT, {"proj-c"})
    assert get_hidden_projects(BASE_URL, TENANT) == {"proj-a"}
    assert get_hidden_projects(BASE_URL, OTHER_TENANT) == {"proj-b"}
    assert get_hidden_projects(OTHER_BASE, TENANT) == {"proj-c"}


def test_unhide_project(hidden_file):
    set_hidden_projects(BASE_URL, TENANT, {"proj-1", "proj-2"})
    unhide_project(BASE_URL, TENANT, "proj-1")
    assert get_hidden_projects(BASE_URL, TENANT) == {"proj-2"}


def test_auto_add_projects_defaults_to_true():
    QgsSettings().remove("Rana/auto_add_projects")
    assert auto_add_projects() is True


def test_set_auto_add_projects_round_trip():
    set_auto_add_projects(False)
    try:
        assert auto_add_projects() is False
    finally:
        QgsSettings().remove("Rana/auto_add_projects")


@pytest.fixture()
def visibility_file(tmp_path):
    """Patch project_visibility_file() to use a temp path."""
    path = tmp_path / "rana" / "project_visibility.json"
    with patch(
        "rana_qgis_plugin.utils.settings.project_visibility_file",
        return_value=path,
    ):
        yield path


def test_project_visibility_missing_file(visibility_file):
    assert get_project_visibility(BASE_URL, TENANT) == {}


def test_project_visibility_malformed_scopes_are_ignored(visibility_file):
    visibility_file.parent.mkdir()
    visibility_file.write_text(
        json.dumps(
            {
                f"{BASE_URL}|{TENANT}": {"p1": True},
                f"{BASE_URL}|{OTHER_TENANT}": {"p1": "yes"},  # non-bool value
                f"{OTHER_BASE}|{TENANT}": ["p1"],  # not a dict
            }
        ),
        encoding="utf-8",
    )
    assert get_project_visibility(BASE_URL, TENANT) == {"p1": True}
    assert get_project_visibility(BASE_URL, OTHER_TENANT) == {}
    assert get_project_visibility(OTHER_BASE, TENANT) == {}


def test_set_project_visibility_scopes_are_isolated(visibility_file):
    set_project_visibility(BASE_URL, TENANT, {"a": True})
    set_project_visibility(BASE_URL, OTHER_TENANT, {"b": False})
    set_project_visibility(OTHER_BASE + "/", TENANT, {"c": True})
    assert get_project_visibility(BASE_URL, TENANT) == {"a": True}
    assert get_project_visibility(BASE_URL, OTHER_TENANT) == {"b": False}
    assert get_project_visibility(OTHER_BASE, TENANT) == {"c": True}


def test_set_empty_project_visibility_removes_scope(visibility_file):
    set_project_visibility(BASE_URL, TENANT, {"a": True})
    set_project_visibility(BASE_URL, TENANT, {})
    assert get_project_visibility(BASE_URL, TENANT) == {}


@pytest.mark.parametrize("default", [True, False])
def test_stamp_new_projects_keeps_existing_entries(visibility_file, default):
    set_project_visibility(BASE_URL, TENANT, {"old-shown": True, "old-hidden": False})
    result = stamp_new_projects(
        BASE_URL, TENANT, ["old-shown", "old-hidden", "new"], default
    )
    expected = {"old-shown": True, "old-hidden": False, "new": default}
    assert result == expected
    assert get_project_visibility(BASE_URL, TENANT) == expected


def test_stamp_new_projects_without_new_ids_does_not_write(visibility_file):
    set_project_visibility(BASE_URL, TENANT, {"a": True})
    mtime = visibility_file.stat().st_mtime_ns
    stamp_new_projects(BASE_URL, TENANT, ["a"], False)
    assert visibility_file.stat().st_mtime_ns == mtime


def test_hide_project_writes_explicit_entry_and_keeps_others(visibility_file):
    set_project_visibility(BASE_URL, TENANT, {"a": True, "b": True})
    hide_project(BASE_URL, TENANT, "a")
    assert get_project_visibility(BASE_URL, TENANT) == {"a": False, "b": True}
