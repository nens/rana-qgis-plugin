import json
import tempfile
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from qgis.core import QgsApplication, QgsSettings

from rana_qgis_plugin.constant import (
    COGNITO_LOGOUT_ENDPOINT,
    RANA_API_VERSION_PREFIX,
    RANA_CLENUP_CACHE_ON_CLOSE_ENTRY,
    RANA_MODELS_DIR_NAME,
    RANA_PROJECTS_DIR_NAME,
    RANA_SETTINGS_ENTRY,
    RANA_TENANT_ENTRY,
)
from rana_qgis_plugin.utils.log import plugin_log_warn


def logout_redirect_uri() -> str:
    return f"{base_url()}/auth/callback/cognito/logout"


def logout_redirect_uri_encoded() -> str:
    return quote(logout_redirect_uri(), safe="")


def logout_url() -> str:
    return f"{COGNITO_LOGOUT_ENDPOINT}?client_id={cognito_client_id()}&logout_uri={logout_redirect_uri_encoded()}"


def rana_root_dir() -> str:
    default = str(Path.home() / "Rana")
    return QgsSettings().value(f"{RANA_SETTINGS_ENTRY}/root_dir", default)


def set_rana_root_dir(root_dir: str) -> None:
    root_dir = str(Path(root_dir).expanduser())
    QgsSettings().setValue(f"{RANA_SETTINGS_ENTRY}/root_dir", root_dir)
    sync_legacy_working_dir()


def hcc_working_dir() -> str:
    working_dir = Path(rana_root_dir()) / RANA_MODELS_DIR_NAME
    working_dir.mkdir(parents=True, exist_ok=True)
    return str(working_dir)


def sync_legacy_working_dir(overwrite: bool = True) -> None:
    settings = QgsSettings()
    if overwrite or not settings.value("threedi/working_dir"):
        settings.setValue("threedi/working_dir", hcc_working_dir())


def rana_cache_dir() -> str:
    cache_dir = Path(rana_root_dir()) / RANA_PROJECTS_DIR_NAME
    cache_dir.mkdir(parents=True, exist_ok=True)
    return str(cache_dir)


def rana_open_cache_dir() -> str:
    default = str(Path(tempfile.gettempdir()) / "rana_downloads")
    return QgsSettings().value(f"{RANA_SETTINGS_ENTRY}/open_cache_dir", default)


def simulation_cache_dir() -> Path:
    """Return the QGIS-profile cache directory used by simulations."""
    return Path(QgsApplication.qgisSettingsDirPath()) / "rana" / "simulation_cache"


def set_rana_open_cache_dir(cache_dir: str) -> None:
    QgsSettings().setValue(f"{RANA_SETTINGS_ENTRY}/open_cache_dir", cache_dir)


def cleanup_cache_on_close() -> bool:
    return QgsSettings().value(RANA_CLENUP_CACHE_ON_CLOSE_ENTRY, False, type=bool)


def set_cleanup_cache_on_close(value: bool) -> None:
    QgsSettings().setValue(f"{RANA_SETTINGS_ENTRY}/cleanup_cache_on_close", value)


def get_use_plugin_excepthook() -> bool:
    return QgsSettings().value(
        f"{RANA_SETTINGS_ENTRY}/use_plugin_excepthook", True, type=bool
    )


def get_hcc_url_override() -> Optional[str]:
    value = QgsSettings().value("Rana/hcc_url")
    return value if value else None


def get_advanced_settings() -> dict:
    advanced_settings = {}
    settings_names = ["use_plugin_excepthook", "hcc_url", "rana_api_version_prefix"]
    for setting_name in settings_names:
        value = QgsSettings().value(f"{RANA_SETTINGS_ENTRY}/{setting_name}")
        if value is not None:
            advanced_settings[setting_name] = value
    return advanced_settings


def hide_project(base_url: str, tenant_id: str, project_id: str) -> None:
    """Mark a single project as hidden in the visibility store."""
    visibility = get_project_visibility(base_url, tenant_id)
    visibility[project_id] = False
    set_project_visibility(base_url, tenant_id, visibility)


def auto_add_projects() -> bool:
    """Whether projects seen for the first time are shown automatically."""
    return QgsSettings().value(
        f"{RANA_SETTINGS_ENTRY}/auto_add_projects", True, type=bool
    )


def set_auto_add_projects(value: bool) -> None:
    QgsSettings().setValue(f"{RANA_SETTINGS_ENTRY}/auto_add_projects", value)


def project_visibility_file() -> Path:
    return (
        Path(QgsApplication.qgisSettingsDirPath()) / "rana" / "project_visibility.json"
    )


def read_project_visibility() -> dict[str, dict[str, bool]]:
    """Read the visibility store.

    Invalid scopes are dropped entirely, but a malformed entry within an
    otherwise valid scope is dropped on its own: the project it belongs to
    is then treated as unlisted, falling back to the current auto-add
    default instead of losing every other entry in that scope.
    """
    path = project_visibility_file()
    if not path.exists():
        return {}

    try:
        with path.open("r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        plugin_log_warn(f"Could not read project visibility from {path}: {error}")
        return {}

    if not isinstance(data, dict):
        plugin_log_warn(f"Ignoring invalid project visibility data in {path}")
        return {}

    visibility: dict[str, dict[str, bool]] = {}

    for key, scope in data.items():
        if not isinstance(key, str) or not isinstance(scope, dict):
            plugin_log_warn(
                f"Ignoring invalid project visibility scope {key!r} in {path}"
            )
            continue
        entries = {
            project_id: visible
            for project_id, visible in scope.items()
            if isinstance(project_id, str) and isinstance(visible, bool)
        }
        if len(entries) != len(scope):
            plugin_log_warn(
                f"Dropped invalid project visibility entries for scope {key!r} in {path}"
            )
        visibility[key] = entries
    return visibility


def visibility_key(base_url: str, tenant_id: str) -> str:
    return f"{base_url.rstrip('/')}|{tenant_id}"


def get_project_visibility(base_url: str, tenant_id: str) -> dict[str, bool]:
    """Return project id -> visible for the given backend and tenant."""
    return dict(read_project_visibility().get(visibility_key(base_url, tenant_id), {}))


def set_project_visibility(
    base_url: str, tenant_id: str, visibility: dict[str, bool]
) -> None:
    """Overwrite the project visibility for the given backend and tenant."""
    path = project_visibility_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = read_project_visibility()
    key = visibility_key(base_url, tenant_id)
    if visibility:
        data[key] = visibility
    else:
        data.pop(key, None)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f)
    tmp.replace(path)


def stamp_new_projects(
    base_url: str, tenant_id: str, project_ids: list[str], default: bool
) -> dict[str, bool]:
    """Give projects without an entry the default visibility; return all entries."""
    visibility = get_project_visibility(base_url, tenant_id)
    new_ids = [pid for pid in project_ids if pid not in visibility]
    if new_ids:
        visibility.update({pid: default for pid in new_ids})
        set_project_visibility(base_url, tenant_id, visibility)
    return visibility


def initialize_settings() -> None:
    """Sets up the settings with default values"""
    settings = QgsSettings()

    settings.setValue(
        f"{RANA_SETTINGS_ENTRY}/cognito_client_id",
        settings.value(
            f"{RANA_SETTINGS_ENTRY}/cognito_client_id", "250mkcukj5tn6lblsd6ka42c0a"
        ),
    )
    settings.setValue(
        f"{RANA_SETTINGS_ENTRY}/cognito_client_id_native",
        settings.value(
            f"{RANA_SETTINGS_ENTRY}/cognito_client_id_native",
            "2epleb6bkli509b0a6fmddcrj6",
        ),
    )
    settings.setValue(
        f"{RANA_SETTINGS_ENTRY}/base_url",
        settings.value(
            f"{RANA_SETTINGS_ENTRY}/base_url", "https://www.ranawaterintelligence.com"
        ),
    )

    root_dir = settings.value(
        f"{RANA_SETTINGS_ENTRY}/root_dir", str(Path.home() / "Rana")
    )
    settings.setValue(f"{RANA_SETTINGS_ENTRY}/root_dir", root_dir)
    sync_legacy_working_dir(overwrite=False)
    Path(root_dir, RANA_PROJECTS_DIR_NAME).mkdir(parents=True, exist_ok=True)


def set_tenant_id(tenant: str) -> None:
    QgsSettings().setValue(RANA_TENANT_ENTRY, tenant)


def get_tenant_id() -> str:
    return QgsSettings().value(RANA_TENANT_ENTRY)


def set_cognito_client_id(id: str) -> None:
    QgsSettings().setValue(f"{RANA_SETTINGS_ENTRY}/cognito_client_id", id)


def cognito_client_id() -> str:
    return QgsSettings().value(f"{RANA_SETTINGS_ENTRY}/cognito_client_id")


def set_cognito_client_id_native(id: str) -> None:
    QgsSettings().setValue(f"{RANA_SETTINGS_ENTRY}/cognito_client_id_native", id)


def cognito_client_id_native() -> str:
    return QgsSettings().value(f"{RANA_SETTINGS_ENTRY}/cognito_client_id_native")


def set_base_url(url: str) -> None:
    QgsSettings().setValue(f"{RANA_SETTINGS_ENTRY}/base_url", url.rstrip("/"))


def base_url() -> str:
    return QgsSettings().value(f"{RANA_SETTINGS_ENTRY}/base_url")


def api_version_prefix() -> str:
    return QgsSettings().value(
        f"{RANA_SETTINGS_ENTRY}/rana_api_version_prefix", RANA_API_VERSION_PREFIX
    )


def api_url() -> str:
    return f"{base_url()}/{api_version_prefix()}"
