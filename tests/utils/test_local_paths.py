import json
import shutil
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from rana_qgis_plugin.constant import RANA_PROJECTS_DIR_NAME
from rana_qgis_plugin.utils import generic as utils
from rana_qgis_plugin.utils import local_paths


@pytest.fixture
def result_folder_info():
    return {
        "schematisation_id": 1,
        "schematisation_name": "foo",
        "revision_number": 1,
        "simulation_name": "bar",
        "simulation_id": 1337,
    }


@pytest.fixture
def results_folder_subpath(result_folder_info):
    return [
        f"revision {result_folder_info['revision_number']}",
        "results",
        f"{result_folder_info['simulation_name']} ({result_folder_info['simulation_id']})",
    ]


@pytest.mark.parametrize(
    "input_path,expected_output",
    [
        ("/path/to/valid_file.txt", "/path/to/valid_file.txt"),
        (
            '/path/with/most:<special>|cha"r"s/file?name*.txt',
            "/path/with/most__special__cha_r_s/file_name_.txt",
        ),
        # backslash is invalid; on Linux it's treated as part of the filename
        ("/folder/name\\file.txt", "/folder/name_file.txt"),
        # rstrip: trailing dot and space are stripped (Windows limitation)
        ("/folder/name./file.txt", "/folder/name/file.txt"),
        ("/folder/name /file.txt", "/folder/name/file.txt"),
    ],
)
def test_finalize_local_path(input_path, expected_output):
    result = local_paths.get_safe_local_path(input_path)
    assert result == expected_output


@pytest.mark.parametrize(
    "input_path, expected_output",
    [
        ("C:/some/path", "\\\\?\\C:/some/path"),
        (r"\\server\share\folder", r"\\?\UNC\server\share\folder"),
    ],
)
def test_extended_length_path(input_path, expected_output):
    with (
        patch.object(local_paths.os, "name", "nt"),
        patch.object(local_paths.os.path, "abspath", side_effect=lambda path: path),
    ):
        result = local_paths.extended_length_path(input_path)
        assert result == expected_output


def test_get_local_dir_structure():
    rana_root = f"/root/Rana/{RANA_PROJECTS_DIR_NAME}/"
    project = "foo"
    file_id = "baz/bar.txt"
    file_stem = Path(file_id).stem
    local_dir = local_paths.get_local_dir_structure(project, file_id)
    expected_local_dir = rana_root + project + "/files/baz/" + file_stem
    assert local_dir == expected_local_dir


def test_get_local_file_path():
    rana_root = f"/root/Rana/{RANA_PROJECTS_DIR_NAME}/"
    project = "foo"
    file_id = "baz/bar.txt"
    file_name = Path(file_id).name
    file_stem = Path(file_id).stem
    local_path = local_paths.get_local_file_path(project, file_id)
    expected_local_path = (
        rana_root + project + "/files/baz/" + file_stem + "/" + file_name
    )
    assert local_path == expected_local_path
    assert Path(local_path).parent == Path(
        local_paths.get_local_dir_structure(project, file_id)
    )


def test_get_local_publication_dir_structure():
    rana_root = f"/root/Rana/{RANA_PROJECTS_DIR_NAME}/"
    project = "foo"
    file_id = "bar.txt"
    file_stem = Path(file_id).stem
    publication_tree = ["publication", "map", "folder"]
    local_dir = local_paths.get_local_publication_dir_structure(
        project, file_id, publication_tree
    )
    publication_tree_path = "/".join(publication_tree)
    expected_local_dir = (
        rana_root + project + "/publications/" + publication_tree_path + "/" + file_stem
    )
    assert local_dir == expected_local_dir


def test_get_local_publication_file_path():
    rana_root = f"/root/Rana/{RANA_PROJECTS_DIR_NAME}/"
    project = "foo"
    file_id = "bar.txt"
    file_stem = Path(file_id).stem
    publication_tree = ["publication", "map", "folder"]
    local_path = local_paths.get_local_publication_file_path(
        project, file_id, publication_tree
    )
    publication_tree_path = "/".join(publication_tree)
    expected_local_dir = (
        rana_root + project + "/publications/" + publication_tree_path + "/" + file_stem
    )
    assert local_path == expected_local_dir + "/" + file_id
    assert Path(local_path).parent == Path(
        local_paths.get_local_publication_dir_structure(
            project, file_id, publication_tree
        )
    )


def test_get_local_publication_data_path_mirrors_rana_path():
    rana_root = f"/root/Rana/{RANA_PROJECTS_DIR_NAME}/"
    path = local_paths.get_local_publication_data_path(
        "foo", "map_1", "rasters/2024/dem.tif"
    )
    assert path == rana_root + "foo/publications/map_1/files/rasters/2024/dem.tif"


def test_get_local_publication_data_path_distinct_for_same_name():
    path_2024 = local_paths.get_local_publication_data_path(
        "foo", "map_1", "rasters/2024/dem.tif"
    )
    path_2020 = local_paths.get_local_publication_data_path(
        "foo", "map_1", "rasters/2020/dem.tif"
    )
    assert path_2024 != path_2020


def test_get_local_publication_style_path():
    rana_root = f"/root/Rana/{RANA_PROJECTS_DIR_NAME}/"
    path = local_paths.get_local_publication_style_path(
        "foo", "map_1", ["0:Overview", "1:Base", "0:DEM"]
    )
    assert (
        path == rana_root + "foo/publications/map_1/styling/0_Overview/1_Base/0_DEM.qml"
    )


def test_get_local_results_dir_no_local_data(
    tmp_path, result_folder_info, results_folder_subpath
):
    results_folder = local_paths.get_local_results_dir(
        str(tmp_path), **result_folder_info
    )
    expected_folder = str(
        tmp_path
        / result_folder_info["schematisation_name"]
        / "revision 1"
        / "results"
        / f"{result_folder_info['simulation_name']} ({result_folder_info['simulation_id']})"
    )
    assert results_folder == expected_folder


def test_get_local_results_dir_with_local_schema(
    tmp_path, result_folder_info, results_folder_subpath
):
    workdir = Path(tmp_path)
    schemadir = workdir.joinpath(result_folder_info["schematisation_name"])
    schemadir.mkdir(parents=True, exist_ok=True)
    results_folder = local_paths.get_local_results_dir(
        str(workdir), **result_folder_info
    )
    expected_folder = str(schemadir.joinpath(*results_folder_subpath))
    assert results_folder == expected_folder


def test_get_local_results_dir_with_local_rev(
    tmp_path, result_folder_info, results_folder_subpath
):
    workdir = Path(tmp_path)
    schemadir = workdir.joinpath(result_folder_info["schematisation_name"])
    revdir = schemadir.joinpath(f"revision {result_folder_info['revision_number']}")
    revdir.mkdir(parents=True, exist_ok=True)
    # create schematisation config
    config_path = Path(schemadir) / "admin" / "schematisation.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config = {
        "id": result_folder_info["schematisation_id"],
        "name": result_folder_info["schematisation_name"],
        "revisions": [result_folder_info["revision_number"]],
        "wip_parent_revision": 1,
    }
    with open(config_path, "w") as f:
        json.dump(config, f)
    results_folder = local_paths.get_local_results_dir(
        str(workdir), **result_folder_info
    )
    expected_folder = str(schemadir.joinpath(*results_folder_subpath))
    assert results_folder == expected_folder


def test_get_local_results_dir_with_colon(
    tmp_path, result_folder_info, results_folder_subpath
):
    workdir = Path(tmp_path)
    result_folder_info["simulation_name"] = "foo:bar"
    schemadir = workdir.joinpath("foo")
    schemadir.mkdir(parents=True, exist_ok=True)
    results_folder = local_paths.get_local_results_dir(
        str(workdir), **result_folder_info
    )
    expected_folder = str(schemadir.joinpath(*results_folder_subpath)).replace(
        "bar", "foo_bar"
    )
    assert results_folder == expected_folder


def test_get_local_schematisation_revision_dir_not_found(tmp_path):
    """Returns None when schematisation is not found locally and create=False."""
    result = local_paths.get_local_schematisation_revision_dir(
        str(tmp_path), 999, "nonexistent", 1, create=False
    )
    assert result is None


def test_get_local_schematisation_revision_dir_no_working_dir():
    """Returns None when working_dir is empty."""
    result = local_paths.get_local_schematisation_revision_dir(
        "", 1, "foo", 1, create=False
    )
    assert result is None


def test_get_local_schematisation_revision_dir_found(tmp_path, result_folder_info):
    """Returns the revision dir when it exists locally."""
    workdir = tmp_path
    schemadir = workdir / result_folder_info["schematisation_name"]
    revdir = schemadir / f"revision {result_folder_info['revision_number']}"
    revdir.mkdir(parents=True, exist_ok=True)
    # create schematisation config
    config_path = schemadir / "admin" / "schematisation.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config = {
        "id": result_folder_info["schematisation_id"],
        "name": result_folder_info["schematisation_name"],
        "revisions": [result_folder_info["revision_number"]],
        "wip_parent_revision": 1,
    }
    with open(config_path, "w") as f:
        json.dump(config, f)

    result = local_paths.get_local_schematisation_revision_dir(
        str(workdir),
        result_folder_info["schematisation_id"],
        result_folder_info["schematisation_name"],
        result_folder_info["revision_number"],
        create=False,
    )
    assert result == revdir


def test_get_local_schematisation_revision_dir_creates(tmp_path, result_folder_info):
    """Creates the revision dir when create=True."""
    result = local_paths.get_local_schematisation_revision_dir(
        str(tmp_path),
        result_folder_info["schematisation_id"],
        result_folder_info["schematisation_name"],
        result_folder_info["revision_number"],
        create=True,
    )
    assert result is not None
    assert result.exists()


def test_get_local_results_dir_from_meta_complete(tmp_path, result_folder_info):
    """Returns results dir when meta is complete and revision exists."""
    workdir = tmp_path
    schemadir = workdir / result_folder_info["schematisation_name"]
    revdir = schemadir / f"revision {result_folder_info['revision_number']}"
    revdir.mkdir(parents=True, exist_ok=True)
    config_path = schemadir / "admin" / "schematisation.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config = {
        "id": result_folder_info["schematisation_id"],
        "name": result_folder_info["schematisation_name"],
        "revisions": [result_folder_info["revision_number"]],
        "wip_parent_revision": 1,
    }
    with open(config_path, "w") as f:
        json.dump(config, f)

    meta = {
        "schematisation": {
            "id": result_folder_info["schematisation_id"],
            "name": result_folder_info["schematisation_name"],
            "version": result_folder_info["revision_number"],
        },
        "simulation": {
            "id": result_folder_info["simulation_id"],
            "name": result_folder_info["simulation_name"],
        },
    }
    result = local_paths.get_local_results_dir_from_meta(meta, str(workdir))
    expected = str(
        revdir
        / "results"
        / f"{result_folder_info['simulation_name']} ({result_folder_info['simulation_id']})"
    )
    assert result == expected


def test_get_local_results_dir_from_meta_incomplete():
    """Returns None when meta is missing required fields."""
    meta = {
        "schematisation": {"id": 1, "name": "foo"},
        "simulation": {},  # missing name and id
    }
    result = local_paths.get_local_results_dir_from_meta(meta, "/tmp/fake")
    assert result is None


def test_get_local_results_dir_from_meta_no_local_revision(tmp_path):
    """Returns None when revision doesn't exist locally (create=False)."""
    meta = {
        "schematisation": {"id": 999, "name": "nonexistent", "version": 1},
        "simulation": {"id": 42, "name": "sim"},
    }
    result = local_paths.get_local_results_dir_from_meta(meta, str(tmp_path))
    assert result is None
    publication_version = {
        "maps": [
            {
                "name": "map_1",
                "layers": [
                    {"type": "layer", "name": "foo", "some_id": 1},
                    {
                        "type": "folder",
                        "name": "bar",
                        "layers": [{"type": "layer", "name": "foo", "some_id": 2}],
                    },
                ],
            }
        ]
    }
    tree_1 = ["map_1", "foo"]
    tree_2 = ["map_1", "bar", "foo"]
    assert (
        utils.find_publication_map_layer_from_tree(publication_version, tree_1)[
            "some_id"
        ]
        == 1
    )
    assert (
        utils.find_publication_map_layer_from_tree(publication_version, tree_2)[
            "some_id"
        ]
        == 2
    )


@pytest.fixture
def communication():
    return MagicMock()


@pytest.fixture
def tmp_cache_dir(tmp_path):
    """A temporary cache directory with some files and subdirs."""
    (tmp_path / "file1.txt").write_text("data")
    (tmp_path / "file2.txt").write_text("data")
    subdir = tmp_path / "subdir"
    subdir.mkdir()
    (subdir / "nested.txt").write_text("nested")
    return tmp_path


def test_cleanup_folder(tmp_cache_dir, communication):
    """All files and subdirs inside the folder are removed."""
    local_paths.cleanup_folder(tmp_cache_dir, communication)
    assert tmp_cache_dir.exists()
    assert list(tmp_cache_dir.iterdir()) == []
    communication.log_warn.assert_not_called()


def test_cleanup_folder_nonexistent_dir(communication):
    """If the folder does not exist, no error is raised."""
    local_paths.cleanup_folder(
        Path("/nonexistent/path/rana_cache_test_xyz"), communication
    )
    communication.log_warn.assert_not_called()


def test_cleanup_folder_logs_warn_on_failure(tmp_cache_dir, communication):
    """If a deletion fails, log_warn is called and no exception is raised."""
    with pytest.MonkeyPatch().context() as mp:
        mp.setattr(
            shutil,
            "rmtree",
            lambda *a, **kw: (_ for _ in ()).throw(OSError("Permission denied")),
        )
        local_paths.cleanup_folder(tmp_cache_dir, communication)

    assert communication.log_warn.called
