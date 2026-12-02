from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QPixmap

from rana_qgis_plugin.widgets.info_models import FieldValue
from rana_qgis_plugin.widgets.publication_info_dialog import PublicationGeneralWidget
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
    assert widget.labels["name"].styleSheet() == ""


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


def test_general_widget_links_bare_urls_in_description(qgis_application):
    widget = PublicationGeneralWidget()
    widget.set_general_info(
        make_info(description=FieldValue("See https://example.com"))
    )

    html = widget.labels["description"].text()
    assert 'href="https://example.com"' in html


def test_general_widget_set_avatar(qgis_application):
    widget = PublicationGeneralWidget()
    avatar = QPixmap(16, 16)
    widget.set_avatar(avatar)
    assert widget.labels["user_icon"].pixmap().size().width() == 16
    widget.set_avatar(None)
    assert widget.labels["user_icon"].pixmap().isNull()


def test_maps_widget_renders_tree_and_expands_all_nodes(qgis_application):
    from rana_qgis_plugin.widgets.publication_info_dialog import PublicationMapsWidget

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
    from rana_qgis_plugin.widgets.publication_info_dialog import PublicationMapsWidget

    widget = PublicationMapsWidget()
    widget.set_map_tree([], version_available=False)
    assert widget.status_label.text() == "No published version"
    widget.set_map_tree([], maps_failed=True)
    assert widget.status_label.text() == "Maps could not be loaded"

    widget.set_map_tree([MapNode("Missing", "layer", file_missing=True)])
    assert widget.tree.topLevelItem(0).text(1) == "File not found"


def test_publication_info_dialog_populates_both_boxes(qgis_application):
    from rana_qgis_plugin.api_error_signals import ApiErrorSignals
    from rana_qgis_plugin.widgets.publication_info_dialog import PublicationInfoDialog

    dialog = PublicationInfoDialog({}, None, ApiErrorSignals(), None)
    model = PublicationInfoModel(
        {"name": "Publication", "description": "Details"},
        {"maps": [{"name": "Map", "layers": []}]},
        {},
    )

    dialog.populate(model)

    assert dialog.general_widget.labels["name"].text() == "Publication"
    assert dialog.maps_widget.tree.topLevelItem(0).text(0) == "Map"
