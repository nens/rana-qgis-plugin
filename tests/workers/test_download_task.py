import io
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from rana_qgis_plugin.utils.data_models import (
    DataType,
    PathSegment,
    RanaPublicationFileData,
)
from rana_qgis_plugin.workers.download import (
    DownloadTask,
    PublicationFileDownloadContext,
    RanaFileDownloader,
    select_raster_qml,
    select_vector_qml,
)


def test_download_task_downloads_jobs_sequentially():
    pass
    first = MagicMock(file_id="first")
    second = MagicMock(file_id="second")
    task = DownloadTask([first, second])

    assert task.run()
    first.download_file.assert_called_once()
    second.download_file.assert_called_once()
    assert task.successful_files == ["first", "second"]


def test_download_task_reports_failed_file():
    pass
    downloader = MagicMock(file_id="broken")

    def fail(signals):
        signals.failed.emit("download failed")

    downloader.download_file.side_effect = fail
    task = DownloadTask([downloader])

    assert not task.run()
    assert task.failed_files == [("broken", "download failed")]


def test_download_task_normalizes_integer_file_id_for_signals():
    downloader = MagicMock(file_id=123)
    started_files = []
    task = DownloadTask([downloader])
    task.file_started.connect(started_files.append)

    assert task.run()

    assert started_files == ["123"]
    assert task.successful_files == ["123"]


def _style_zip(**members: str) -> bytes:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zip_file:
        for name, content in members.items():
            zip_file.writestr(name, content)
    return archive.getvalue()


QML_WITH_RANA_PROPERTIES = """<!DOCTYPE qgis>
<qgis version="3.40.0">
  <customproperties>
    <Option type="Map">
      <Option name="rana/style_dirty" type="bool" value="true"/>
      <Option name="rana/project_id" type="QString" value="stale-project"/>
      <Option name="variableNames" type="QString" value="keep-me"/>
    </Option>
  </customproperties>
</qgis>
"""


def _downloader_for(tmp_path: Path, data_type: str, file_name: str, zip_bytes: bytes):
    context = MagicMock()
    context.local_dir = tmp_path
    context.local_file_path = tmp_path / file_name
    context.get_style_zips.return_value = [zip_bytes]
    return RanaFileDownloader(
        {"id": "project"},
        {"id": file_name, "data_type": data_type, "descriptor_id": "descriptor"},
        context,
    )


def test_postprocess_strips_rana_properties_from_downloaded_vector_style(
    tmp_path: Path,
):
    downloader = _downloader_for(
        tmp_path,
        "vector",
        "roads.gpkg",
        _style_zip(**{"points.qml": QML_WITH_RANA_PROPERTIES}),
    )

    downloader.postprocess()

    text = (tmp_path / "points.qml").read_text()
    assert "rana/" not in text
    assert "keep-me" in text


def test_postprocess_strips_rana_properties_from_downloaded_raster_style(
    tmp_path: Path,
):
    """The raster style is renamed to the sidecar name QGIS auto-loads, so it
    must be clean on disk before any layer is ever constructed from it."""
    downloader = _downloader_for(
        tmp_path,
        "raster",
        "dem.tif",
        _style_zip(**{"physical_quantity.qml": QML_WITH_RANA_PROPERTIES}),
    )
    downloader._rescale_qml_to_raster_range = lambda qml_path: None

    downloader.postprocess()

    sidecar = tmp_path / "dem.qml"
    assert sidecar.exists(), "physical_quantity.qml should be renamed to <stem>.qml"
    text = sidecar.read_text()
    assert "rana/" not in text
    assert "keep-me" in text


def test_postprocess_leaves_unrelated_sibling_styles_alone(tmp_path: Path):
    """Cached files from one Rana folder share a directory, so the strip must
    touch only what this download extracted."""
    sibling = tmp_path / "other.qml"
    sibling.write_text(QML_WITH_RANA_PROPERTIES)
    downloader = _downloader_for(
        tmp_path,
        "vector",
        "roads.gpkg",
        _style_zip(**{"points.qml": QML_WITH_RANA_PROPERTIES}),
    )

    downloader.postprocess()

    assert "rana/" not in (tmp_path / "points.qml").read_text()
    assert sibling.read_text() == QML_WITH_RANA_PROPERTIES


PUBLICATION_FILE = {
    "id": "roads/roads.gpkg",
    "data_type": "vector",
    "descriptor_id": "descriptor",
}


def postprocess_publication_layers(
    tmp_path: Path, styles: dict[str | None, bytes], *style_ids: str | None
) -> tuple[dict[str, str], MagicMock]:
    """Run postprocess for layers a, b, ... with the given style ids.

    ``styles`` maps a style id to its zip; the key None is the file's own
    style. Returns the QML contents next to the file and the publication
    style fetch mock.
    """
    layers = [
        RanaPublicationFileData(
            file=PUBLICATION_FILE,
            data_type=DataType.vector,
            parent_segments=[PathSegment("0:Map", "Map")],
            layer_segment=PathSegment(f"0:{name}", name),
            display_name=name,
            style_id=style_id,
            layer_in_file=name,
        )
        for name, style_id in zip("abcdef", style_ids)
    ]
    context = PublicationFileDownloadContext(
        "slug", {"publication_id": "pub", "version": 1}, layers, "Pub"
    )
    with (
        patch(
            "rana_qgis_plugin.utils.local_paths.rana_cache_dir",
            return_value=str(tmp_path),
        ),
        patch(
            "rana_qgis_plugin.workers.download.get_publication_style",
            side_effect=lambda style_id, name: styles[style_id],
        ) as publication_style,
        patch(
            "rana_qgis_plugin.workers.download.get_file_descriptor_style",
            return_value=styles.get(None),
        ),
    ):
        local_dir = context.local_dir
        local_dir.mkdir(parents=True)
        RanaFileDownloader({"id": "project"}, PUBLICATION_FILE, context).postprocess()
    written = {path.name: path.read_text() for path in local_dir.glob("*.qml")}
    return written, publication_style


def test_postprocess_extracts_style_of_every_publication_layer(tmp_path: Path):
    styles = {
        "style-a": _style_zip(**{"a.qml": "<qgis>style-a</qgis>"}),
        "style-b": _style_zip(**{"b.qml": "<qgis>style-b</qgis>"}),
    }

    written, _ = postprocess_publication_layers(tmp_path, styles, "style-a", "style-b")

    assert written == {"a.qml": "<qgis>style-a</qgis>", "b.qml": "<qgis>style-b</qgis>"}


def test_postprocess_fetches_style_shared_by_layers_once(tmp_path: Path):
    styles = {"shared": _style_zip(**{"a.qml": "<qgis>shared</qgis>"})}

    _, publication_style = postprocess_publication_layers(
        tmp_path, styles, "shared", "shared"
    )

    assert publication_style.call_count == 1


def test_postprocess_keeps_own_style_when_other_layer_uses_file_style(tmp_path: Path):
    """The file style holds a QML for every layer, including the styled one."""
    styles = {
        None: _style_zip(
            **{"a.qml": "<qgis>file-a</qgis>", "b.qml": "<qgis>file-b</qgis>"}
        ),
        "style-a": _style_zip(**{"a.qml": "<qgis>own-a</qgis>"}),
    }

    written, _ = postprocess_publication_layers(tmp_path, styles, "style-a", None)

    assert written == {"a.qml": "<qgis>own-a</qgis>", "b.qml": "<qgis>file-b</qgis>"}


@pytest.mark.parametrize(
    "zip_items",
    [
        {"other.qml": "<b/>", "points.qml": "<p/>"},
        {"points.qml": "<p/>"},
        {"styles/points.qml": "<p/>"},
    ],
)
def test_select_vector_qml(zip_items):
    zip_bytes = _style_zip(**zip_items)
    assert select_vector_qml(zip_bytes, "points") == b"<p/>"


def test_select_vector_qml_never_falls_back_to_another_layer():
    zip_bytes = _style_zip(**{"roads.qml": "<r/>"})
    assert select_vector_qml(zip_bytes, "points") is None


def test_select_vector_qml_without_zip_returns_none():
    assert select_vector_qml(None, "points") is None


@pytest.mark.parametrize(
    "zip_items, expected_result_layer",
    [
        (["physical_quantity", "dem"], "physical_quantity.qml"),
        (["other", "dem"], "dem.qml"),
        (["dem"], "dem.qml"),
        (["styles/dem"], "dem.qml"),
    ],
)
def test_select_raster_qml(zip_items, expected_result_layer):
    qml_contents = "<p/>"
    zip_bytes = _style_zip(**{f"{layer}.qml": qml_contents for layer in zip_items})
    result = select_raster_qml(zip_bytes, "dem.tif")
    assert result is not None
    assert result[0] == expected_result_layer
    assert result[1].decode("utf-8") == qml_contents


def test_select_raster_qml_ignores_other_qmls_and_files():
    zip_bytes = _style_zip(**{"anything.qml": "<x/>", "colormap.json": "{}"})
    assert select_raster_qml(zip_bytes, "dem.tif") is None


def test_select_raster_qml_without_zip_returns_none():
    assert select_raster_qml(None, "dem.tif") is None
