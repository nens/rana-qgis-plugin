from unittest.mock import MagicMock, patch

import pytest

from rana_qgis_plugin.utils import api


def make_network_manager(result, content=None, last_http_status=None):
    network_manager = MagicMock()
    network_manager.post.return_value = result
    network_manager.content = content
    network_manager.last_http_status = last_http_status
    return network_manager


def test_conflict_error_carries_version_from_409_detail():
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
        patch(
            "rana_qgis_plugin.utils.time.convert_timestamp_str_to_relative_time",
            return_value="1 hour ago",
        ),
        pytest.raises(api.ConflictError) as error,
    ):
        api.upload_publication_version("p", {"version": 7})

    assert error.value.version == 7
    assert error.value.created_by == "Jane"
    assert error.value.created_at == "1 hour ago"
