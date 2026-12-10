import io
from zipfile import ZipFile

import pytest

from rana_qgis_plugin.utils.zip import read_flat


def read_archive(**members: str) -> dict[str, bytes]:
    archive = io.BytesIO()
    with ZipFile(archive, "w") as zip_file:
        for name, content in members.items():
            zip_file.writestr(name, content)
    with ZipFile(io.BytesIO(archive.getvalue())) as zip_file:
        return read_flat(zip_file)


def test_read_flat_discards_directory_components():
    contents = read_archive(**{"nested/style.qml": "style", "notes.txt": "c"})

    assert contents == {"style.qml": b"style", "notes.txt": b"c"}


def test_read_flat_rejects_duplicate_names():
    with pytest.raises(ValueError, match="Duplicate archive filename"):
        read_archive(**{"one/style.qml": "one", "two/style.qml": "two"})
