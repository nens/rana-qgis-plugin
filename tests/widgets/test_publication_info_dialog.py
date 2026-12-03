from types import SimpleNamespace
from unittest.mock import patch

import pytest
from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import QApplication, QHeaderView

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.network_manager import NetworkUnavailableError
from rana_qgis_plugin.utils.api import RanaFetchError
from rana_qgis_plugin.widgets import publication_info_dialog
from rana_qgis_plugin.widgets.info_models import FieldValue
from rana_qgis_plugin.widgets.publication_info_dialog import (
    PublicationGeneralWidget,
    PublicationInfoDialog,
    PublicationMapsWidget,
)
from rana_qgis_plugin.widgets.publication_info_models import (
    MapNode,
    PublicationGeneralInfo,
    PublicationInfoModel,
)


def make_info(**overrides) -> PublicationGeneralInfo:
    fields = {
        "name": FieldValue("My publication"),
        "created": FieldValue("01-01-2026 10:00"),
        "description": FieldValue("Text"),
        "creator": FieldValue("Jane Doe"),
        "avatar_user": None,
        "updated": FieldValue("02-01-2026 11:00"),
    }
    fields.update(overrides)
    return PublicationGeneralInfo(**fields)


def test_general_widget_renders_basic_fields(qgis_application):
    widget = PublicationGeneralWidget()
    widget.set_general_info(make_info())
    assert widget.labels["name"].text() == "My publication"
    assert widget.labels["created"].text() == "01-01-2026 10:00"
    assert widget.labels["creator"].text() == "Jane Doe"
    assert widget.labels["updated"].text() == "02-01-2026 11:00"


def test_general_widget_name_stays_bold_under_application_font_stylesheet(
    qgis_application,
):
    app = QApplication.instance()
    app.setStyleSheet('* { font: 10pt "DejaVu Sans"; }')
    try:
        widget = PublicationGeneralWidget()
        widget.set_general_info(make_info())
        widget.show()
        QApplication.processEvents()

        assert widget.labels["name"].fontInfo().bold()
        assert not widget.labels["created"].fontInfo().bold()
    finally:
        app.setStyleSheet("")


def test_general_widget_layout_order(qgis_application):
    widget = PublicationGeneralWidget()
    layout = widget.layout()

    def row_widgets(index):
        item = layout.itemAt(index)
        if item.widget():
            return [item.widget()]
        return [item.layout().itemAt(i).widget() for i in range(item.layout().count())]

    assert layout.count() == 5
    assert row_widgets(0) == [widget.labels["name"]]
    assert widget.labels["created"] in row_widgets(1)
    assert widget.labels["updated"] in row_widgets(2)
    assert widget.labels["creator"] in row_widgets(3)
    assert row_widgets(4) == [widget.labels["description"]]


def test_general_widget_configures_description_as_interactive_rich_text(
    qgis_application,
):
    widget = PublicationGeneralWidget()
    widget.set_general_info(make_info(description=FieldValue("Description")))

    description = widget.labels["description"]
    assert description.text() == "<p>Description</p>\n"
    assert description.textFormat() == Qt.TextFormat.RichText
    assert description.wordWrap()
    assert (
        description.textInteractionFlags()
        == Qt.TextInteractionFlag.TextBrowserInteraction
    )


def test_general_widget_renders_plain_description_text(qgis_application):
    widget = PublicationGeneralWidget()
    widget.set_general_info(make_info(description=FieldValue("Plain text")))

    assert widget.labels["description"].text() == "<p>Plain text</p>\n"


@pytest.mark.parametrize(
    "markdown",
    ["<b>x</b>", '<img src="https://example.com/a.png">'],
)
def test_general_widget_escapes_raw_html_in_description(qgis_application, markdown):
    widget = PublicationGeneralWidget()
    widget.set_general_info(make_info(description=FieldValue(markdown)))

    html = widget.labels["description"].text()
    assert "<b>" not in html
    assert "<img" not in html
    assert "&lt;" in html


def test_general_widget_links_bare_urls_in_description(qgis_application):
    widget = PublicationGeneralWidget()
    widget.set_general_info(
        make_info(description=FieldValue("See https://example.com"))
    )

    html = widget.labels["description"].text()
    assert 'href="https://example.com"' in html


def test_general_widget_keeps_markdown_link_unnested(qgis_application):
    widget = PublicationGeneralWidget()
    widget.set_general_info(
        make_info(description=FieldValue("[https://x.nl](https://x.nl)"))
    )

    html = widget.labels["description"].text()
    assert html.count("<a ") == 1
    assert html.count('href="https://x.nl"') == 1
    assert "[" not in html


def test_general_widget_renders_angle_bracket_autolink(qgis_application):
    widget = PublicationGeneralWidget()
    widget.set_general_info(make_info(description=FieldValue("<https://x.nl>")))

    assert 'href="https://x.nl"' in widget.labels["description"].text()


@pytest.mark.parametrize(
    ("url", "opened"),
    [
        ("https://example.com", True),
        ("http://example.com", True),
        ("HTTPS://example.com", True),
        ("file:///etc/passwd", False),
        ("javascript:alert(1)", False),
    ],
)
def test_link_activation_opens_only_web_urls(qgis_application, url, opened):
    with patch.object(publication_info_dialog.QDesktopServices, "openUrl") as open_url:
        publication_info_dialog.open_web_link(url)

    assert open_url.called == opened


def test_general_widget_set_avatar(qgis_application):
    widget = PublicationGeneralWidget()
    avatar = QPixmap(16, 16)
    widget.set_avatar(avatar)
    assert widget.labels["user_icon"].pixmap().size().width() == 16
    widget.set_avatar(None)
    assert widget.labels["user_icon"].pixmap().isNull()


def test_maps_widget_renders_tree_and_expands_all_nodes(qgis_application):
    widget = PublicationMapsWidget()
    widget.set_map_tree(
        [
            MapNode(
                "Overview",
                "map",
                children=[
                    MapNode(
                        "Sources",
                        "folder",
                        children=[MapNode("Roads", "layer", "vector")],
                    )
                ],
            )
        ]
    )

    assert [widget.tree.headerItem().text(i) for i in range(2)] == ["Name", "Type"]
    root = widget.tree.topLevelItem(0)
    assert root.text(0) == "Overview"
    assert root.text(1) == "Map"
    assert root.font(0).bold()
    assert root.isExpanded()
    assert root.child(0).child(0).text(1) == "vector"


def test_maps_widget_shows_empty_states(qgis_application):
    widget = PublicationMapsWidget()
    widget.set_map_tree([], maps_failed=True)
    assert widget.status_label.text() == "Maps could not be loaded"

    widget.set_map_tree([MapNode("Missing", "layer", file_missing=True)])
    assert widget.tree.topLevelItem(0).text(1) == "File not found"


def test_publication_info_dialog_populates_both_boxes(qgis_application, loader):
    with patch.object(PublicationInfoDialog, "fetch", return_value=None):
        dialog = PublicationInfoDialog({}, None, ApiErrorSignals(), loader)
    model = PublicationInfoModel(
        {"name": "Publication", "description": "Details"},
        {"maps": [{"name": "Map", "layers": []}]},
        {},
    )

    dialog.populate(model)

    assert dialog.general_widget.labels["name"].text() == "Publication"
    assert dialog.maps_widget.tree.topLevelItem(0).text(0) == "Map"


PUBLICATION = {"id": "p1", "name": "Publication"}
VERSION = {"version": 3, "maps": [{"name": "Map", "layers": []}]}
FILES = {"items": [{"file": {"id": "f1", "data_type": "vector"}}]}


class StubLoader(QObject):
    """Loader with the real avatar signal and a placeholder avatar."""

    avatar_updated = pyqtSignal(str, QPixmap)

    def get_avatar_for_user(self, user):
        return QPixmap(8, 8)


@pytest.fixture
def loader():
    return StubLoader()


@pytest.fixture
def signals():
    return ApiErrorSignals()


@pytest.fixture
def api():
    """Patch the three publication API calls at the dialog's module boundary."""
    with (
        patch.object(
            publication_info_dialog, "get_publication_details", return_value=PUBLICATION
        ) as details,
        patch.object(
            publication_info_dialog,
            "get_publication_version_details",
            return_value=VERSION,
        ) as version,
        patch.object(
            publication_info_dialog,
            "get_publication_version_files",
            return_value=FILES,
        ) as files,
    ):
        yield SimpleNamespace(details=details, version=version, files=files)


def fetch_error(status=500):
    return RanaFetchError("boom", "url", {}, status)


def test_fetch_success_populates_general_and_maps(
    qgis_application, signals, loader, api
):
    dialog = PublicationInfoDialog({"id": "p1"}, None, signals, loader)

    api.version.assert_called_once_with("p1", latest=True)
    api.files.assert_called_once_with("p1", 3)
    assert dialog.error_label.isHidden()
    assert dialog.general_widget.labels["name"].text() == "Publication"
    assert dialog.maps_widget.tree.topLevelItem(0).text(0) == "Map"


def test_fetch_version_404_is_not_an_error(qgis_application, signals, loader, api):
    api.version.side_effect = fetch_error(404)
    received = []
    signals.fetch_error_occurred.connect(lambda msg, flag: received.append(msg))

    dialog = PublicationInfoDialog({"id": "p1"}, None, signals, loader)

    api.files.assert_not_called()
    assert received == []
    assert dialog.error_label.isHidden()
    assert dialog.general_widget.labels["name"].text() == "Publication"
    assert dialog.maps_widget.status_label.isHidden()
    assert not dialog.maps_widget.tree.isHidden()
    assert dialog.maps_widget.tree.topLevelItemCount() == 0


def test_fetch_details_failure_aborts(qgis_application, signals, loader, api):
    error = fetch_error()
    api.details.side_effect = error
    received = []
    signals.fetch_error_occurred.connect(lambda msg, flag: received.append((msg, flag)))

    dialog = PublicationInfoDialog({"id": "p1"}, None, signals, loader)

    api.version.assert_not_called()
    assert dialog.error_label.text() == (
        f"Failed to load publication information: {error}"
    )
    assert received == [(str(error), False)]
    assert dialog.refresh_button.isEnabled()


def test_fetch_details_no_connection(qgis_application, signals, loader, api):
    api.details.side_effect = NetworkUnavailableError()
    lost = []
    signals.connection_lost.connect(lambda: lost.append(True))

    dialog = PublicationInfoDialog({"id": "p1"}, None, signals, loader)

    assert dialog.error_label.text() == "No connection to Rana"
    assert lost == [True]


@pytest.mark.parametrize("failing", ["version", "files"])
def test_fetch_maps_failure_still_populates_general(
    qgis_application, signals, loader, api, failing
):
    getattr(api, failing).side_effect = fetch_error()

    dialog = PublicationInfoDialog({"id": "p1"}, None, signals, loader)

    assert dialog.error_label.text() == "Failed to load publication maps"
    assert dialog.general_widget.labels["name"].text() == "Publication"
    assert dialog.maps_widget.status_label.text() == "Maps could not be loaded"
    assert dialog.refresh_button.isEnabled()


def test_fetch_maps_no_connection_still_populates_general(
    qgis_application, signals, loader, api
):
    api.files.side_effect = NetworkUnavailableError()

    dialog = PublicationInfoDialog({"id": "p1"}, None, signals, loader)

    assert dialog.error_label.text() == "No connection to Rana while loading maps"
    assert dialog.general_widget.labels["name"].text() == "Publication"


def test_refresh_clears_error_after_recovery(qgis_application, signals, loader, api):
    api.details.side_effect = [fetch_error(), PUBLICATION]

    dialog = PublicationInfoDialog({"id": "p1"}, None, signals, loader)
    assert not dialog.error_label.isHidden()
    dialog.refresh_button.click()

    assert dialog.error_label.isHidden()
    assert dialog.general_widget.labels["name"].text() == "Publication"


def test_maps_widget_sizes_type_column_to_contents(qgis_application):
    widget = PublicationMapsWidget()
    header = widget.tree.header()

    assert header.sectionResizeMode(0) == QHeaderView.ResizeMode.Stretch
    assert header.sectionResizeMode(1) == QHeaderView.ResizeMode.ResizeToContents
    assert not header.stretchLastSection()


def test_maps_widget_hides_status_label_unless_it_has_text(qgis_application):
    widget = PublicationMapsWidget()
    assert widget.status_label.isHidden()

    widget.set_map_tree([], maps_failed=True)
    assert not widget.status_label.isHidden()

    widget.set_map_tree([MapNode("Map", "map")])
    assert widget.status_label.isHidden()
    assert not widget.tree.isHidden()


def test_maps_widget_hides_empty_tree_in_empty_states(qgis_application):
    widget = PublicationMapsWidget()
    widget.set_map_tree([], maps_failed=True)

    assert widget.tree.isHidden()


def test_maps_widget_tree_height_follows_row_count(qgis_application):
    def tree_hint_height(count):
        widget = PublicationMapsWidget()
        widget.set_map_tree([MapNode(f"Map {i}", "map") for i in range(count)])
        return widget.tree.sizeHint().height()

    assert tree_hint_height(3) < tree_hint_height(12)


def test_maps_widget_icons_distinguish_maps_folders_and_layers(qgis_application):
    widget = PublicationMapsWidget()
    widget.set_map_tree(
        [
            MapNode(
                "Map",
                "map",
                children=[
                    MapNode("Folder", "folder"),
                    MapNode("Roads", "layer", "vector"),
                    MapNode("Missing", "layer", "vector", file_missing=True),
                ],
            )
        ]
    )
    map_item = widget.tree.topLevelItem(0)
    folder, roads, missing = (map_item.child(i) for i in range(3))

    icons = [item.icon(0) for item in (map_item, folder, roads, missing)]
    assert all(not icon.isNull() for icon in icons)
    assert len({icon.cacheKey() for icon in icons}) == 4
    assert missing.toolTip(0) == "File not found"
    assert missing.text(1) == "File not found"


def test_dialog_starts_at_initial_width_even_with_short_description(
    qgis_application, signals, loader, api
):
    api.details.return_value = {"id": "p1", "name": "Publication", "description": "Hi"}

    dialog = PublicationInfoDialog({"id": "p1"}, None, signals, loader)

    assert dialog.width() == publication_info_dialog.INITIAL_WIDTH


def test_creator_avatar_is_shown_and_updated_when_fetched(
    qgis_application, signals, loader, api
):
    api.details.return_value = {**PUBLICATION, "creator": {"id": "u1"}}
    dialog = PublicationInfoDialog({"id": "p1"}, None, signals, loader)
    icon = dialog.general_widget.labels["user_icon"]
    assert icon.pixmap().width() == 8

    loader.avatar_updated.emit("someone-else", QPixmap(16, 16))
    assert icon.pixmap().width() == 8
    loader.avatar_updated.emit("u1", QPixmap(16, 16))
    assert icon.pixmap().width() == 16
