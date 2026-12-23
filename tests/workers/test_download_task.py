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
    FileDownloadContext,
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


def _downloader_for(
    tmp_path: Path, monkeypatch, data_type: str, file_name: str, zip_bytes: bytes
) -> tuple[RanaFileDownloader, Path]:
    """Return a downloader for a Files-tree file and the directory it writes to."""
    monkeypatch.setattr(
        "rana_qgis_plugin.utils.local_paths.rana_cache_dir", lambda: str(tmp_path)
    )
    monkeypatch.setattr(
        "rana_qgis_plugin.workers.download.get_file_descriptor_style",
        lambda *_: zip_bytes,
    )
    context = FileDownloadContext("slug", file_name, "descriptor", data_type)
    downloader = RanaFileDownloader(
        {"id": "project"},
        {"id": file_name, "data_type": data_type, "descriptor_id": "descriptor"},
        context,
    )
    return downloader, context.local_dir


def test_postprocess_strips_rana_properties_from_downloaded_vector_style(
    tmp_path: Path, monkeypatch
):
    downloader, local_dir = _downloader_for(
        tmp_path,
        monkeypatch,
        "vector",
        "roads.gpkg",
        _style_zip(**{"points.qml": QML_WITH_RANA_PROPERTIES}),
    )

    downloader.postprocess()

    text = (local_dir / "points.qml").read_text()
    assert "rana/" not in text
    assert "keep-me" in text


def test_postprocess_strips_rana_properties_from_downloaded_raster_style(
    tmp_path: Path, monkeypatch
):
    """The raster style is renamed to the sidecar name QGIS auto-loads, so it
    must be clean on disk before any layer is ever constructed from it."""
    downloader, local_dir = _downloader_for(
        tmp_path,
        monkeypatch,
        "raster",
        "dem.tif",
        _style_zip(**{"physical_quantity.qml": QML_WITH_RANA_PROPERTIES}),
    )
    downloader._rescale_qml_to_raster_range = MagicMock()

    downloader.postprocess()

    sidecar = local_dir / "dem.qml"
    assert sidecar.exists(), "physical_quantity.qml should be renamed to <stem>.qml"
    assert not (local_dir / "physical_quantity.qml").exists()
    text = sidecar.read_text()
    assert "rana/" not in text
    assert "keep-me" in text
    downloader._rescale_qml_to_raster_range.assert_called_once_with(sidecar)


VECTOR_FILE = {
    "id": "roads/roads.gpkg",
    "data_type": "vector",
    "descriptor_id": "descriptor",
}
RASTER_FILE = {
    "id": "rasters/dem.tif",
    "data_type": "raster",
    "descriptor_id": "descriptor",
}


@pytest.fixture
def cache_dir(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr(
        "rana_qgis_plugin.utils.local_paths.rana_cache_dir", lambda: str(tmp_path)
    )
    return tmp_path / "slug" / "publications" / "Pub_pub"


def publication_layer(
    name: str,
    file: dict = VECTOR_FILE,
    index: int = 0,
    style_id: str | None = None,
    layer_in_file: str | None = None,
) -> RanaPublicationFileData:
    return RanaPublicationFileData(
        file=file,
        data_type=DataType(file["data_type"]),
        parent_segments=[PathSegment("0:Map", "Map")],
        layer_segment=PathSegment(f"{index}:{name}", name),
        display_name=name,
        style_id=style_id,
        layer_in_file=layer_in_file or name,
    )


def publication_context(*layers: RanaPublicationFileData):
    return PublicationFileDownloadContext(
        "slug", {"publication_id": "pub", "version": 1}, list(layers), "Pub"
    )


def descriptor_for(context: PublicationFileDownloadContext) -> dict:
    """A descriptor whose layer ids and names equal each layer_in_file."""
    return {
        "meta": {
            "layers": [
                {"id": layer.layer_in_file, "name": layer.layer_in_file}
                for layer in context.layers
            ]
        }
    }


MATCHING_DESCRIPTOR = object()


def get_style_files(
    context: PublicationFileDownloadContext,
    publication_zips: dict[str, bytes | None] | None = None,
    file_zip: bytes | None = None,
    descriptor: object = MATCHING_DESCRIPTOR,
):
    """Return the style files and the publication/file style fetch mocks."""
    zips = publication_zips or {}
    if descriptor is MATCHING_DESCRIPTOR:
        descriptor = descriptor_for(context)
    with (
        patch(
            "rana_qgis_plugin.workers.download.get_publication_style",
            side_effect=lambda style_id, name: zips[style_id],
        ) as publication_style,
        patch(
            "rana_qgis_plugin.workers.download.get_file_descriptor_style",
            return_value=file_zip,
        ) as file_style,
        patch(
            "rana_qgis_plugin.workers.download.get_tenant_file_descriptor",
            return_value=descriptor,
        ),
    ):
        context.prepare()
        style_files = context.get_style_files()
    return style_files, publication_style, file_style


def test_style_files_are_one_qml_per_layer_in_the_styling_folder(cache_dir: Path):
    context = publication_context(
        publication_layer("a", index=0, style_id="style-a"),
        publication_layer("b", index=1),
    )
    publication_zips = {"style-a": _style_zip(**{"a.qml": "<own-a/>"})}
    file_zip = _style_zip(**{"a.qml": "<file-a/>", "b.qml": "<file-b/>"})

    style_files, _, _ = get_style_files(context, publication_zips, file_zip)

    assert {(f.path, f.content) for f in style_files} == {
        (cache_dir / "styling" / "0_Map" / "0_a.qml", b"<own-a/>"),
        (cache_dir / "styling" / "0_Map" / "1_b.qml", b"<file-b/>"),
    }


def test_same_vector_layer_with_and_without_publication_style_stays_separate(
    cache_dir: Path,
):
    context = publication_context(
        publication_layer("Same", index=0, style_id="style", layer_in_file="points"),
        publication_layer("Same", index=1, layer_in_file="points"),
    )
    publication_zips = {"style": _style_zip(**{"points.qml": "<publication/>"})}
    file_zip = _style_zip(**{"points.qml": "<file/>"})

    style_files, _, _ = get_style_files(context, publication_zips, file_zip)

    assert [(f.path.name, f.content) for f in style_files] == [
        ("0_Same.qml", b"<publication/>"),
        ("1_Same.qml", b"<file/>"),
    ]


def test_every_style_zip_is_fetched_once(cache_dir: Path):
    context = publication_context(
        publication_layer("a", index=0, style_id="shared"),
        publication_layer("b", index=1, style_id="shared"),
        publication_layer("c", index=2),
        publication_layer("d", index=3),
    )
    publication_zips = {
        "shared": _style_zip(**{"a.qml": "<a/>", "b.qml": "<b/>"}),
    }
    file_zip = _style_zip(**{"c.qml": "<c/>", "d.qml": "<d/>"})

    style_files, publication_style, file_style = get_style_files(
        context, publication_zips, file_zip
    )

    assert len(style_files) == 4
    assert publication_style.call_count == 1
    assert file_style.call_count == 1


@pytest.mark.parametrize("publication_zip", [None, _style_zip(**{"other.qml": "<o/>"})])
def test_publication_style_without_qml_for_layer_falls_back_to_file_style(
    cache_dir: Path, publication_zip
):
    context = publication_context(publication_layer("a", style_id="style"))
    file_zip = _style_zip(**{"a.qml": "<file/>"})

    style_files, _, _ = get_style_files(context, {"style": publication_zip}, file_zip)

    assert [f.content for f in style_files] == [b"<file/>"]


@pytest.mark.parametrize(
    "qml_name, rescale", [("physical_quantity.qml", True), ("dem.qml", False)]
)
def test_raster_style_is_rescaled_only_for_physical_quantity(
    cache_dir: Path, qml_name: str, rescale: bool
):
    context = publication_context(publication_layer("Dem", file=RASTER_FILE))
    file_zip = _style_zip(**{qml_name: "<raster/>"})

    style_files, _, _ = get_style_files(context, file_zip=file_zip)

    assert [(f.path.name, f.rescale) for f in style_files] == [("0_Dem.qml", rescale)]


def test_vector_layer_named_physical_quantity_is_not_rescaled(cache_dir: Path):
    context = publication_context(publication_layer("physical_quantity"))
    file_zip = _style_zip(**{"physical_quantity.qml": "<vector/>"})

    style_files, _, _ = get_style_files(context, file_zip=file_zip)

    assert [(f.content, f.rescale) for f in style_files] == [(b"<vector/>", False)]


def test_postprocess_writes_clean_styles_to_styling_not_next_to_data(cache_dir: Path):
    context = publication_context(
        publication_layer("Dem", file=RASTER_FILE),
    )
    file_zip = _style_zip(**{"physical_quantity.qml": QML_WITH_RANA_PROPERTIES})
    downloader = RanaFileDownloader({"id": "project"}, RASTER_FILE, context)
    downloader._rescale_qml_to_raster_range = MagicMock()

    with (
        patch("rana_qgis_plugin.workers.download.get_file_descriptor_style") as style,
        patch("rana_qgis_plugin.workers.download.get_publication_style"),
    ):
        style.return_value = file_zip
        context.local_dir.mkdir(parents=True)
        downloader.postprocess()

    style_path = cache_dir / "styling" / "0_Map" / "0_Dem.qml"
    assert "rana/" not in style_path.read_text()
    assert "keep-me" in style_path.read_text()
    assert not list((cache_dir / "files").rglob("*.qml"))
    downloader._rescale_qml_to_raster_range.assert_called_once_with(style_path)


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
    assert select_vector_qml(zip_bytes, ["points.qml"]) == b"<p/>"


def test_select_vector_qml_never_falls_back_to_another_layer():
    zip_bytes = _style_zip(**{"roads.qml": "<r/>"})
    assert select_vector_qml(zip_bytes, ["points.qml"]) is None


def test_select_vector_qml_earlier_name_wins():
    zip_bytes = _style_zip(**{"legacy.qml": "<legacy/>", "new.qml": "<new/>"})
    assert select_vector_qml(zip_bytes, ["new.qml", "legacy.qml"]) == b"<new/>"


def test_select_vector_qml_without_zip_returns_none():
    assert select_vector_qml(None, ["points.qml"]) is None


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


def test_layer_name_is_the_descriptor_name_not_the_id(cache_dir: Path):
    context = publication_context(publication_layer("a", layer_in_file="id-1"))
    descriptor = {"meta": {"layers": [{"id": "id-1", "name": "Pipes"}]}}

    get_style_files(context, descriptor=descriptor)

    assert context.get_rana_layer_name(context.layers[0]) == "Pipes"


def test_style_is_selected_by_escaped_rana_layer_name(cache_dir: Path):
    context = publication_context(publication_layer("a", layer_in_file="id-1"))
    descriptor = {"meta": {"layers": [{"id": "id-1", "name": "my layer/1"}]}}
    file_zip = _style_zip(**{"my%20layer%2F1.qml": "<new/>", "id-1.qml": "<old/>"})

    style_files, _, _ = get_style_files(
        context, file_zip=file_zip, descriptor=descriptor
    )

    assert [f.content for f in style_files] == [b"<new/>"]


def test_style_uploaded_under_layer_in_file_is_still_found(cache_dir: Path):
    context = publication_context(publication_layer("a", layer_in_file="id-1"))
    descriptor = {"meta": {"layers": [{"id": "id-1", "name": "Pipes"}]}}
    file_zip = _style_zip(**{"id-1.qml": "<old/>"})

    style_files, _, _ = get_style_files(
        context, file_zip=file_zip, descriptor=descriptor
    )

    assert [f.content for f in style_files] == [b"<old/>"]


@pytest.mark.parametrize(
    "descriptor",
    [
        None,
        {},
        {"meta": None},
        {"meta": {"layers": [{"id": "other", "name": "Other"}]}},
    ],
)
def test_unresolvable_vector_layer_has_no_name_and_no_style(
    cache_dir: Path, descriptor
):
    context = publication_context(publication_layer("a", layer_in_file="id-1"))
    file_zip = _style_zip(**{"id-1.qml": "<old/>", "a.qml": "<a/>"})

    style_files, _, _ = get_style_files(
        context, file_zip=file_zip, descriptor=descriptor
    )

    assert context.get_rana_layer_name(context.layers[0]) is None
    assert style_files == []


def test_layer_name_is_none_before_the_worker_resolved_it(cache_dir: Path):
    context = publication_context(publication_layer("a"))

    assert context.get_rana_layer_name(context.layers[0]) is None


def test_style_files_do_not_fetch_the_descriptor(cache_dir: Path):
    context = publication_context(publication_layer("a"))

    with (
        patch(
            "rana_qgis_plugin.workers.download.get_tenant_file_descriptor",
            return_value=descriptor_for(context),
        ) as file_descriptor,
        patch(
            "rana_qgis_plugin.workers.download.get_file_descriptor_style",
            return_value=None,
        ),
    ):
        context.prepare()
        file_descriptor.reset_mock()
        context.get_style_files()

    file_descriptor.assert_not_called()
