import copy
from typing import Any, Optional


def find_publication_map_layer_from_tree(
    publication_version: dict[str, Any], tree: list[str]
) -> Optional[dict[str, Any]]:
    def traverse_layers(
        layers: list[dict[str, Any]], path: list[str]
    ) -> Optional[dict[str, Any]]:
        for layer in layers:
            if layer["name"] == path[0]:
                if layer["type"] == "layer" and len(path) == 1:
                    return layer
                return traverse_layers(layer.get("layers", []), path[1:])
        return None

    for map_ in publication_version.get("maps", []):
        if map_["name"] == tree[0]:
            return traverse_layers(map_.get("layers", []), tree[1:])
    return None


def drop_deprecated_layer_fields(nodes: list[dict[str, Any]]) -> None:
    """Remove the deprecated read-only top-level ``style_id`` and ``min_max`` from layer nodes, recursively."""
    for node in nodes:
        if node.get("type") == "layer":
            node.pop("style_id", None)
            node.pop("min_max", None)
        drop_deprecated_layer_fields(node.get("layers") or [])


def copy_publication_version_with_style_ids(
    base: dict[str, Any],
    style_ids_by_node_path: dict[str, str],
    version: int,
) -> dict[str, Any]:
    """Copy a publication version and apply style IDs by indexed node path.

    The deprecated read-only top-level ``style_id`` and ``min_max`` fields are
    dropped from all layer nodes, since the create schema only accepts
    ``properties.style_id`` / ``properties.min_max``.

    Raises ValueError when a node path does not resolve in ``base``.
    """
    payload = copy.deepcopy(base)
    for node_path, style_id in style_ids_by_node_path.items():
        node = find_publication_node_by_path(payload, node_path)
        if node is None:
            raise ValueError(f"Publication node not found: {node_path!r}")
        if node.get("properties") is None:
            node["properties"] = {}
        node["properties"]["style_id"] = style_id
    drop_deprecated_layer_fields(payload.get("maps") or [])
    payload["version"] = version
    return payload


def find_publication_node_by_path(
    payload: dict[str, Any], node_path: str
) -> Optional[dict[str, Any]]:
    """Find a publication node by its indexed name path."""
    container: list[dict[str, Any]] = payload.get("maps", [])
    node: Optional[dict[str, Any]] = None
    for segment in node_path.split("/"):
        index_text, _, name = segment.partition(":")
        if not index_text.isdigit() or not name:
            return None
        index = int(index_text)
        if index >= len(container):
            return None
        node = container[index]
        if node.get("name") != name:
            return None
        container = node.get("layers") or []
    return node
