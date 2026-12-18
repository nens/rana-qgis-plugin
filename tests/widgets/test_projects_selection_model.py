import pytest
from qgis.PyQt.QtCore import Qt

from rana_qgis_plugin.widgets.projects_selection_dialog import ProjectsModel

PROJECTS = [{"id": f"p{i}", "name": f"p{i}"} for i in range(10)]
PERSISTED = {f"p{i}": False for i in range(7)}
PERSISTED_AFTER_P0_SHOWN = {**PERSISTED, "p0": True}
NO_SORT = -1
NAME_COLUMN = 1
CHECK_COLUMN = 0


def load(model: ProjectsModel, projects: list[dict] = PROJECTS) -> None:
    model.load_projects(projects, NO_SORT, Qt.SortOrder.AscendingOrder)


def id_at(model: ProjectsModel, row: int) -> str:
    return model.data(model.index(row, NAME_COLUMN), Qt.ItemDataRole.DisplayRole)


def row_of(model: ProjectsModel, project_id: str) -> int:
    for row in range(model.rowCount()):
        if id_at(model, row) == project_id:
            return row
    raise AssertionError(f"{project_id} not displayed")


def set_checked(model: ProjectsModel, project_id: str, checked: bool) -> None:
    state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
    model.setData(
        model.index(row_of(model, project_id), CHECK_COLUMN),
        state,
        Qt.ItemDataRole.CheckStateRole,
    )


def visible_ids(model: ProjectsModel) -> set[str]:
    return {
        id_at(model, row)
        for row in range(model.rowCount())
        if model.data(model.index(row, CHECK_COLUMN), Qt.ItemDataRole.CheckStateRole)
        == Qt.CheckState.Checked
    }


def test_untouched_hidden_projects_stay_hidden_when_one_is_shown():
    model = ProjectsModel(dict(PERSISTED), default_visibility=True)
    load(model)

    set_checked(model, "p0", True)

    assert model.effective_visibility() == PERSISTED_AFTER_P0_SHOWN


def test_confirm_without_changes_keeps_persisted_visibility():
    model = ProjectsModel(dict(PERSISTED), default_visibility=True)
    load(model)

    assert model.effective_visibility() == PERSISTED


def test_hiding_additional_project_adds_explicit_entry():
    model = ProjectsModel(dict(PERSISTED), default_visibility=True)
    load(model)

    set_checked(model, "p9", False)

    assert model.effective_visibility() == {**PERSISTED, "p9": False}


def test_hidden_project_outside_filtered_list_stays_hidden():
    model = ProjectsModel(dict(PERSISTED), default_visibility=True)
    load(model, [PROJECTS[9]])

    set_checked(model, "p9", True)

    assert model.effective_visibility() == {**PERSISTED, "p9": True}
    assert model.effective_visibility()["p0"] is False


def test_override_survives_reload_after_filter_change():
    model = ProjectsModel(dict(PERSISTED), default_visibility=True)
    load(model)
    set_checked(model, "p0", True)

    load(model, [PROJECTS[1]])

    assert visible_ids(model) == set()
    assert model.effective_visibility() == PERSISTED_AFTER_P0_SHOWN


def test_set_all_hidden_then_show_one_leaves_only_that_visible():
    model = ProjectsModel(dict(PERSISTED), default_visibility=True)
    load(model)

    model.set_all_visible(False)
    set_checked(model, "p0", True)

    assert visible_ids(model) == {"p0"}
    expected = {f"p{i}": i == 0 for i in range(10)}
    assert model.effective_visibility() == expected


@pytest.mark.parametrize("default", [True, False])
def test_unlisted_projects_follow_default_and_are_not_persisted(default):
    model = ProjectsModel(dict(PERSISTED), default_visibility=default)
    load(model)

    assert ({"p7", "p8", "p9"} <= visible_ids(model)) is default
    assert model.effective_visibility() == PERSISTED
