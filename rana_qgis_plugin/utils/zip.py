"""Safe helpers for reading flat ZIP archives."""

from pathlib import Path
from zipfile import ZipFile


def read_flat(zip_file: ZipFile) -> dict[str, bytes]:
    """Read files into a name -> content dict, discarding archive directories.

    Duplicate resulting names are rejected to prevent silent overwrites.
    """
    contents: dict[str, bytes] = {}
    for member in zip_file.infolist():
        if member.is_dir():
            continue
        filename = Path(member.filename).name
        if not filename:
            continue
        if filename in contents:
            raise ValueError(f"Duplicate archive filename: {filename}")
        contents[filename] = zip_file.read(member)
    return contents
