from unittest.mock import MagicMock, patch

import pytest

from rana_qgis_plugin.utils import api


def make_network_manager(result, content=None, last_http_status=None):
    network_manager = MagicMock()
    network_manager.post.return_value = result
    network_manager.content = content
    network_manager.last_http_status = last_http_status
    return network_manager


def test_conflict_error_carries_409_detail():
    content = {
        "detail": {
            "version": 7,
            "created_at": "2026-12-14T10:00:00Z",
            "created_by_name": "Jane",
        }
    }
    network_manager = make_network_manager(
        (False, "Conflict"), content=content, last_http_status=409
    )

    with (
        patch.object(api, "NetworkManager", return_value=network_manager),
        patch.object(api, "get_authcfg_id", return_value="cfg"),
        patch.object(api, "get_tenant_id", return_value="t"),
        patch.object(api, "api_url", return_value="https://api"),
        pytest.raises(api.ConflictError) as error,
    ):
        api.upload_publication_version("p", {"version": 7})

    assert error.value.detail == content["detail"]


@pytest.mark.parametrize(
    "content",
    [
        ["not", "a", "dict"],
        "plain text body",
        None,
        {"detail": "version 7 already exists"},
    ],
)
def test_conflict_error_detail_is_always_a_dict(content):
    network_manager = make_network_manager(
        (False, "Conflict"), content=content, last_http_status=409
    )

    with (
        patch.object(api, "NetworkManager", return_value=network_manager),
        patch.object(api, "get_authcfg_id", return_value="cfg"),
        patch.object(api, "get_tenant_id", return_value="t"),
        patch.object(api, "api_url", return_value="https://api"),
        pytest.raises(api.ConflictError) as error,
    ):
        api.upload_publication_version("p", {"version": 7})

    assert error.value.detail == {}


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ({"items": [{"ref": "newest"}, {"ref": "older"}]}, "newest"),
        ({"items": []}, None),
    ],
)
def test_latest_file_ref_uses_the_newest_history_item(response, expected):
    with (
        patch.object(api, "get_tenant_id", return_value="tenant"),
        patch.object(api, "api_url", return_value="https://api"),
        patch.object(api, "simple_fetch", return_value=response) as fetch,
    ):
        assert api.get_latest_file_ref("project", "folder/file.tif") == expected

    fetch.assert_called_once_with(
        "https://api/tenants/tenant/projects/project/files/history",
        {"limit": 1, "path": "folder/file.tif"},
    )
