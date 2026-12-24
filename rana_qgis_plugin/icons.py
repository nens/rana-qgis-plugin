import os.path

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QIcon, QPainter, QPixmap
from qgis.PyQt.QtWidgets import QApplication, QStyle

# Base path for the icons directory
ICONS_DIR = os.path.join(os.path.dirname(__file__), "icons")

# Exported custom icons
login_icon = QIcon(os.path.join(ICONS_DIR, "login.svg"))
logout_icon = QIcon(os.path.join(ICONS_DIR, "logout.svg"))
refresh_icon = QIcon(os.path.join(ICONS_DIR, "refresh.svg"))
rana_icon = QIcon(os.path.join(ICONS_DIR, "rana.svg"))
separator_icon = QIcon(os.path.join(ICONS_DIR, "separator.svg"))
ellipsis_icon = QIcon(os.path.join(ICONS_DIR, "ellipsis.svg"))
settings_icon = QgsApplication.getThemeIcon("/processingAlgorithm.svg")
add_icon = QIcon(os.path.join(ICONS_DIR, "add.svg"))

copy_icon = QIcon(os.path.join(ICONS_DIR, "copy.svg"))
download_icon = QIcon(os.path.join(ICONS_DIR, "download.svg"))
edit_icon = QIcon(os.path.join(ICONS_DIR, "edit.svg"))
dir_icon = QIcon(os.path.join(ICONS_DIR, "folder.svg"))
history_icon = QIcon(os.path.join(ICONS_DIR, "history.svg"))
link_icon = QIcon(os.path.join(ICONS_DIR, "link.svg"))
refresh_icon = QIcon(os.path.join(ICONS_DIR, "refresh.svg"))
style_icon = QIcon(os.path.join(ICONS_DIR, "style.svg"))
trash_icon = QIcon(os.path.join(ICONS_DIR, "trash.svg"))
upload_icon = QIcon(os.path.join(ICONS_DIR, "upload.svg"))
wms_icon = QIcon(os.path.join(ICONS_DIR, "wms.svg"))
new_icon = QIcon(os.path.join(ICONS_DIR, "new.svg"))
publications_icon = QIcon(os.path.join(ICONS_DIR, "publications.svg"))


BADGE_ICON_SIZE = 64

_publications_update_icon: QIcon | None = None


def icon_with_badge(base_icon: QIcon, badge_icon: QIcon) -> QIcon:
    """Return a new icon: base_icon with badge_icon painted into its bottom-right corner."""
    size = BADGE_ICON_SIZE
    badge_size = size // 2
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.drawPixmap(0, 0, base_icon.pixmap(QSize(size, size)))
    painter.drawPixmap(
        size - badge_size,
        size - badge_size,
        badge_icon.pixmap(QSize(badge_size, badge_size)),
    )
    painter.end()
    return QIcon(pixmap)


def publications_update_icon() -> QIcon:
    """Publications icon with an update warning badge, built on first use."""
    # Assigning to the module-level cache requires an explicit global declaration.
    global _publications_update_icon
    if _publications_update_icon is None:
        _publications_update_icon = icon_with_badge(
            publications_icon,
            QgsApplication.getThemeIcon("/mIconWarning.svg"),
        )
    return _publications_update_icon
