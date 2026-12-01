"""Rana publication data items for the QGIS Browser."""

from rana_qgis_plugin.data_items.rana_actions import RanaAction


def notify_not_available(loader, action: RanaAction) -> None:
    """Show an info message that a publication action is not available yet."""
    loader.communication.bar_info(f"{action.value} is not available yet")
