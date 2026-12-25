"""Overnight item e (owner decision 2026-12-03): export on Windows by handle. These run everywhere: names Windows
reserves are refused on every platform, and the export layer's choices are the platform's."""

from __future__ import annotations

import pytest

from clouddiskexplorer_mcp import export


@pytest.mark.parametrize("name", ["CON", "con", "NUL.txt", "aux.log", "COM1", "com9.bin", "LPT3", "LPT¹",
                                  "CONIN$", "conout$.x", "PRN", "NUL .txt", "com1  .x"])
def test_reserved_names_are_refused(tmp_path, name):
    with pytest.raises(export.ExportError, match="reserves|plain file name"):
        export.file_name(name)
    with pytest.raises(export.ExportError, match="reserves"):
        export.open_folder(tmp_path, f"case/{name}")
    assert list(tmp_path.iterdir()) == []  # refused before anything is made


@pytest.mark.parametrize("name", ["console", "COMX", "con2", "lpt10", "nullable.txt", "CONFIG", "NUL x.txt", "a NUL .txt"])
def test_names_that_only_start_like_one_are_kept(tmp_path, name):
    assert export.file_name(name) == name
    target, fd = export.open_folder(tmp_path, name)
    export.close_dir(fd)
    assert target.is_dir()


@pytest.mark.parametrize("part", ["case.", "case "])
def test_a_folder_part_ending_in_a_dot_or_space_is_refused(tmp_path, part):
    with pytest.raises(export.ExportError, match="end in a dot or"):
        export.open_folder(tmp_path, part)


def test_the_folder_handle_closes_either_way(tmp_path):
    target, fd = export.open_folder(tmp_path, "a/b")
    assert (target / export.LOG_NAME).is_file()
    export.close_dir(fd)
    with pytest.raises(OSError):
        export.close_dir(fd)  # closed once
