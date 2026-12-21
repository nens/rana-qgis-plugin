from unittest.mock import patch

import pytest
from qgis.core import Qgis, QgsSettings
from qgis.PyQt.QtCore import QEvent, QPoint, Qt, QTimer
from qgis.PyQt.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QTreeView,
)

from e2e.test_utils import (
    click_context_menu_action,
    click_tree_item,
    make_modal_handler,
)
from rana_qgis_plugin.auth import is_authenticated
from rana_qgis_plugin.constant import RANA_AUTHCFG_ENTRY
from rana_qgis_plugin.utils.api import get_tenant_projects
from rana_qgis_plugin.utils.settings import (
    auto_add_projects,
    base_url,
    get_project_visibility,
    get_tenant_id,
    set_auto_add_projects,
    set_project_visibility,
)
from rana_qgis_plugin.widgets.projects_selection_dialog import ProjectsSelectionDialog
from rana_qgis_plugin.widgets.settings_dialog import RanaSettingsDialog


def simulate_external_refocus(plugin, qgis_application):
    """Simulate returning from an external application.

    Hides the main window so QApplication.activeWindow() returns None, then sends
    WindowDeactivate (which should set the flag) and WindowActivate (which should
    trigger refresh). Restores the window afterwards.
    """
    main_window = plugin.iface.mainWindow()
    main_window.hide()
    qgis_application.processEvents()
    QApplication.sendEvent(main_window, QEvent(QEvent.Type.WindowDeactivate))
    qgis_application.processEvents()
    main_window.show()
    qgis_application.processEvents()
    QApplication.sendEvent(main_window, QEvent(QEvent.Type.WindowActivate))
    qgis_application.processEvents()


def test_smoke(plugin, request):
    plugin.iface.mainWindow().setWindowTitle(request.node.nodeid)
    assert plugin.rana_root_item is not None


def test_login_logout(plugin, qtbot, request):
    """Test logout and login via context menu clicks."""
    plugin.iface.mainWindow().setWindowTitle(request.node.nodeid)

    root = plugin.rana_root_item

    # Step 1: the plugin fixture has stored a valid authcfg so we are already
    # logged in. Verify Logout is present in the context menu.
    assert is_authenticated()
    assert any(a.text() == "Logout" for a in root.actions(None))

    # Step 2: open context menu and click Logout.
    click_context_menu_action(qtbot, root, "Logout")

    # Step 3: verify Login is in the context menu again.
    assert any(a.text() == "Login" for a in root.actions(None))

    # Step 4: verify no authcfg is stored in settings.
    assert not QgsSettings().value(RANA_AUTHCFG_ENTRY)


def test_refocus_triggers_refresh(plugin, qtbot, qgis_application):
    """WindowDeactivate→WindowActivate from external app triggers refresh."""
    root = plugin.data_item_provider.root_item
    tree = plugin.browser_dock.findChild(QTreeView)
    assert tree is not None, "Browser tree not found"
    model = tree.model()
    root_index = next(
        (
            model.index(row, 0)
            for row in range(model.rowCount())
            if model.sourceModel().dataItem(model.mapToSource(model.index(row, 0)))
            is root
        ),
        None,
    )
    assert root_index is not None, "No browser index for Rana root"
    tree.expand(root_index)
    qtbot.waitUntil(
        lambda: (
            root.children() is not None
            and root.state() == Qgis.BrowserItemState.Populated
        ),
        timeout=30000,
    )

    with patch.object(root, "refresh") as mock_refresh:
        simulate_external_refocus(plugin, qgis_application)
        mock_refresh.assert_called_once()


def test_refocus_not_triggered_by_settings_dialog(plugin, qtbot, qgis_application):
    """Opening and closing the settings dialog must not trigger a refresh."""
    root = plugin.data_item_provider.root_item

    def dismiss(qtbot, modal):
        modal.reject()

    with patch.object(root, "refresh") as mock_refresh:
        QTimer.singleShot(200, make_modal_handler(qtbot, QDialog, dismiss))
        plugin.rana_root_item.open_settings()
        qtbot.waitUntil(
            lambda: (
                not any(
                    widget.isVisible() and widget.isModal()
                    for widget in qgis_application.topLevelWidgets()
                    if isinstance(widget, QDialog)
                )
            ),
            timeout=5000,
        )

        mock_refresh.assert_not_called()


def test_select_projects(plugin, qtbot, rana_project_factory):
    names = [rana_project_factory()["name"] for _ in range(3)]

    try:
        tree = plugin.browser_dock.findChild(QTreeView)
        assert tree is not None

        tree_model = tree.model()
        rana_index = next(
            (
                tree_model.index(row, 0)
                for row in range(tree_model.rowCount())
                if tree_model.data(tree_model.index(row, 0)).startswith("Rana")
            ),
            None,
        )
        assert rana_index is not None, "Rana item not found in browser tree"
        plugin.rana_root_item.refresh()
        click_tree_item(tree, rana_index, qtbot)
        qtbot.waitUntil(
            lambda: all(
                name in {child.name() for child in plugin.rana_root_item.children()}
                for name in names
            ),
            timeout=30000,
        )
        child_by_name = {
            child.name(): child for child in plugin.rana_root_item.children()
        }
        hidden_name = names[0]
        click_context_menu_action(
            qtbot, child_by_name[hidden_name], "Don't show this project"
        )
        qtbot.waitUntil(
            lambda: (
                hidden_name
                not in {child.name() for child in plugin.rana_root_item.children()}
            ),
            timeout=30000,
        )
        visible_names = {child.name() for child in plugin.rana_root_item.children()}
        assert sorted(visible_names) == sorted(names[1:])
        # Open projects selector
        click_context_menu_action(qtbot, plugin.rana_root_item, "Select projects")
        qtbot.waitUntil(
            lambda: isinstance(
                QApplication.activeModalWidget(), ProjectsSelectionDialog
            ),
            timeout=10000,
        )
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, ProjectsSelectionDialog)
        model = dialog.projects_model
        qtbot.waitUntil(
            lambda: (
                {model.data(model.index(row, 1)) for row in range(model.rowCount())}
                == set(names)
            ),
            timeout=30000,
        )

        # assert checkbox states
        def checkbox_index(name):
            return next(
                (
                    model.index(row, 0)
                    for row in range(model.rowCount())
                    if model.data(model.index(row, 1)) == name
                ),
                None,
            )

        for name in names:
            assert checkbox_index(name) is not None
            expected_cb_state = (
                Qt.CheckState.Unchecked if name == names[0] else Qt.CheckState.Checked
            )
            assert (
                model.data(checkbox_index(name), Qt.ItemDataRole.CheckStateRole)
                == expected_cb_state
            )
        # uncheck first checkbox
        first_index = checkbox_index(names[0])
        qtbot.mouseClick(
            dialog.projects_tv.viewport(),
            Qt.MouseButton.LeftButton,
            pos=dialog.projects_tv.visualRect(first_index).center(),
        )
        qtbot.waitUntil(
            lambda: (
                model.data(first_index, Qt.ItemDataRole.CheckStateRole)
                == Qt.CheckState.Checked
            ),
            timeout=5000,
        )
        # check second checkbox
        second_index = checkbox_index(names[1])
        qtbot.mouseClick(
            dialog.projects_tv.viewport(),
            Qt.MouseButton.LeftButton,
            pos=dialog.projects_tv.visualRect(second_index).center(),
        )
        qtbot.waitUntil(
            lambda: (
                model.data(second_index, Qt.ItemDataRole.CheckStateRole)
                == Qt.CheckState.Unchecked
            ),
            timeout=5000,
        )
        # close dialog
        buttons = dialog.findChild(QDialogButtonBox)
        assert buttons is not None
        with qtbot.waitSignal(dialog.finished, timeout=5000):
            qtbot.mouseClick(
                buttons.button(QDialogButtonBox.StandardButton.Ok),
                Qt.MouseButton.LeftButton,
            )
        qtbot.waitUntil(
            lambda: (
                {child.name() for child in plugin.rana_root_item.children()}
                == {names[0], names[2]}
            ),
            timeout=30000,
        )
    finally:
        set_project_visibility(base_url(), get_tenant_id(), {})


@pytest.fixture
def auto_add_cleanup(authenticated):
    """Start each test with auto-add on; restore the setting and store afterwards."""
    before = auto_add_projects()
    set_auto_add_projects(True)
    yield
    set_auto_add_projects(before)
    set_project_visibility(base_url(), get_tenant_id(), {})


def click_ok(qtbot, dialog):
    buttons = dialog.findChild(QDialogButtonBox)
    with qtbot.waitSignal(dialog.finished, timeout=5000):
        qtbot.mouseClick(
            buttons.button(QDialogButtonBox.StandardButton.Ok),
            Qt.MouseButton.LeftButton,
        )


def set_checkbox(qtbot, checkbox, checked):
    if checkbox.isChecked() != checked:
        # A checkbox stretched across a dialog only reacts to clicks on its
        # indicator or label, not at the widget's center.
        pos = QPoint(checkbox.sizeHint().width() // 2, checkbox.height() // 2)
        qtbot.mouseClick(checkbox, Qt.MouseButton.LeftButton, pos=pos)
    assert checkbox.isChecked() == checked


def open_selection_dialog(plugin, qtbot) -> ProjectsSelectionDialog:
    click_context_menu_action(qtbot, plugin.rana_root_item, "Select projects")
    qtbot.waitUntil(
        lambda: isinstance(QApplication.activeModalWidget(), ProjectsSelectionDialog),
        timeout=10000,
    )
    return QApplication.activeModalWidget()


def with_settings_dialog(plugin, qtbot, action):
    """Open the settings dialog and run action(dialog) while it is shown."""
    QTimer.singleShot(
        200, make_modal_handler(qtbot, RanaSettingsDialog, lambda _, dlg: action(dlg))
    )
    plugin.rana_root_item.open_settings()


def set_auto_add_in_settings_dialog(plugin, qtbot, checked):
    def action(dialog):
        set_checkbox(qtbot, dialog.findChild(QCheckBox), checked)
        dialog.accept()

    with_settings_dialog(plugin, qtbot, action)


def set_auto_add_in_selection_dialog(plugin, qtbot, checked):
    dialog = open_selection_dialog(plugin, qtbot)
    set_checkbox(qtbot, dialog.auto_add_checkbox, checked)
    click_ok(qtbot, dialog)


def auto_add_in_settings_dialog(plugin, qtbot) -> bool:
    state = []

    def action(dialog):
        state.append(dialog.findChild(QCheckBox).isChecked())
        dialog.reject()

    with_settings_dialog(plugin, qtbot, action)
    return state[0]


def auto_add_in_selection_dialog(plugin, qtbot) -> bool:
    dialog = open_selection_dialog(plugin, qtbot)
    checked = dialog.auto_add_checkbox.isChecked()
    with qtbot.waitSignal(dialog.finished, timeout=5000):
        dialog.reject()
    return checked


def refresh_and_expand_rana(plugin, qtbot):
    tree = plugin.browser_dock.findChild(QTreeView)
    tree_model = tree.model()
    rana_index = next(
        tree_model.index(row, 0)
        for row in range(tree_model.rowCount())
        if tree_model.data(tree_model.index(row, 0)).startswith("Rana")
    )
    plugin.rana_root_item.refresh()
    click_tree_item(tree, rana_index, qtbot)


def listed_project_names(plugin) -> set[str]:
    return {child.name() for child in plugin.rana_root_item.children()}


def test_auto_add_new_projects(plugin, qtbot, auto_add_cleanup, rana_project_factory):
    # The checkbox in the settings dialog and in the selection dialog stay in sync
    for checked in (False, True):
        set_auto_add_in_selection_dialog(plugin, qtbot, checked)
        assert auto_add_in_settings_dialog(plugin, qtbot) is checked
    for checked in (False, True):
        set_auto_add_in_settings_dialog(plugin, qtbot, checked)
        assert auto_add_in_selection_dialog(plugin, qtbot) is checked

    # Auto-add on: a new project is listed after a refresh
    listed_name = rana_project_factory()["name"]
    refresh_and_expand_rana(plugin, qtbot)
    qtbot.waitUntil(lambda: listed_name in listed_project_names(plugin), timeout=30000)

    # Auto-add off: a new project is not listed...
    set_auto_add_in_settings_dialog(plugin, qtbot, False)
    project = rana_project_factory()
    name = project["name"]
    refresh_and_expand_rana(plugin, qtbot)
    # createChildren stamps new projects; wait for that before checking the list
    qtbot.waitUntil(
        lambda: project["id"] in get_project_visibility(base_url(), get_tenant_id()),
        timeout=30000,
    )
    assert name not in listed_project_names(plugin)
    assert listed_name in listed_project_names(plugin)

    # ...but it is in the selection dialog, unchecked, and can be added from there
    dialog = open_selection_dialog(plugin, qtbot)
    model = dialog.projects_model
    qtbot.waitUntil(
        lambda: (
            name in {model.data(model.index(row, 1)) for row in range(model.rowCount())}
        ),
        timeout=30000,
    )
    row = next(
        row
        for row in range(model.rowCount())
        if model.data(model.index(row, 1)) == name
    )
    index = model.index(row, 0)
    assert model.data(index, Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Unchecked
    qtbot.mouseClick(
        dialog.projects_tv.viewport(),
        Qt.MouseButton.LeftButton,
        pos=dialog.projects_tv.visualRect(index).center(),
    )
    click_ok(qtbot, dialog)
    qtbot.waitUntil(lambda: name in listed_project_names(plugin), timeout=30000)
