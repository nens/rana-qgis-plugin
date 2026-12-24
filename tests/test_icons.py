from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QImage, QPixmap

from rana_qgis_plugin import icons

SIZE = 64


def solid_icon(color: QColor) -> QIcon:
    pixmap = QPixmap(SIZE, SIZE)
    pixmap.fill(color)
    return QIcon(pixmap)


def render(icon: QIcon) -> QImage:
    return icon.pixmap(QSize(SIZE, SIZE)).toImage()


def test_icon_with_badge_paints_bottom_right_only(qgis_application):
    base = solid_icon(QColor("blue"))
    badge = solid_icon(QColor("red"))

    result = icons.icon_with_badge(base, badge)

    assert not result.isNull()
    base_img = render(base)
    result_img = render(result)
    half = SIZE // 2
    for x in range(SIZE):
        for y in range(SIZE):
            in_corner = x >= half and y >= half
            if in_corner:
                assert result_img.pixelColor(x, y) == QColor("red")
            else:
                assert result_img.pixelColor(x, y) == base_img.pixelColor(x, y)


def test_icon_with_badge_keeps_transparent_base_outside_badge(qgis_application):
    transparent_base = QPixmap(SIZE, SIZE)
    transparent_base.fill(Qt.GlobalColor.transparent)
    badge = solid_icon(QColor("red"))
    base = QIcon(transparent_base)

    result_img = render(icons.icon_with_badge(base, badge))

    assert result_img.pixelColor(0, 0).alpha() == 0
    assert result_img.pixelColor(SIZE - 1, SIZE - 1) == QColor("red")


def test_publications_update_icon_is_cached(qgis_application, monkeypatch):
    monkeypatch.setattr(icons, "_publications_update_icon", None)

    first = icons.publications_update_icon()
    second = icons.publications_update_icon()

    assert first is second
    assert not first.isNull()


def test_publications_update_icon_shows_badge(qgis_application, monkeypatch):
    monkeypatch.setattr(icons, "_publications_update_icon", None)

    base_img = render(icons.publications_icon)
    update_img = render(icons.publications_update_icon())

    half = SIZE // 2
    assert update_img.pixelColor(0, 0) == base_img.pixelColor(0, 0)
    assert any(
        update_img.pixelColor(x, y) != base_img.pixelColor(x, y)
        for x in range(half, SIZE)
        for y in range(half, SIZE)
    )
