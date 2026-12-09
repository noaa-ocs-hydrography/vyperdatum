"""
Tests for how DB() puts the vyperdatum grids folder on pyproj's data dir.

Before: every DB() call prepended the folder again, so the data dir grew
("grids:grids:grids:...:conda/share/proj"), and the whole list was written
into output metadata. Now the folder is put first exactly once.

Uses the real VYPER_GRIDS folder (needed to import vyperdatum anyway);
no transforms are run. pyproj's data dir is restored after each test.
"""
import os

import pyproj as pp
import pytest

from vyperdatum.db import DB


def _norm(path):
    return os.path.normcase(os.path.normpath(path))


def _parts():
    return [p for p in pp.datadir.get_data_dir().split(os.pathsep) if p]


@pytest.fixture(autouse=True)
def restore_data_dir():
    saved = pp.datadir.get_data_dir()
    yield
    pp.datadir.set_data_dir(saved)


def test_grids_folder_added_once():
    db = DB()
    for _ in range(5):
        DB()
    parts = [_norm(p) for p in _parts()]
    target = _norm(db.db_dir)
    assert parts[0] == target
    assert parts.count(target) == 1


def test_old_repeated_list_is_cleaned(tmp_path):
    target = DB().db_dir
    other = str(tmp_path)
    # what the data dir looked like after many calls with the old code
    pp.datadir.set_data_dir(os.pathsep.join([target, target, target + os.sep, other, target]))
    DB()
    assert [_norm(p) for p in _parts()] == [_norm(target), _norm(other)]


def test_grids_folder_moved_to_front():
    target = DB().db_dir
    # PROJ needs a proj.db in the first folder, so use another real PROJ data
    # dir (e.g. pyproj's own) as the one that starts in front.
    others = [p for p in _parts()
              if _norm(p) != _norm(target) and os.path.isfile(os.path.join(p, "proj.db"))]
    if not others:
        pytest.skip("no second PROJ data dir with a proj.db on this machine")
    other = others[0]
    pp.datadir.set_data_dir(os.pathsep.join([other, target]))
    DB()
    assert [_norm(p) for p in _parts()] == [_norm(target), _norm(other)]


def test_no_change_when_already_first(tmp_path):
    target = DB().db_dir
    before = os.pathsep.join([target, str(tmp_path)])
    pp.datadir.set_data_dir(before)
    DB()
    assert pp.datadir.get_data_dir() == before


def test_empty_db_dir_raises():
    db = DB()
    db.db_dir = ""
    with pytest.raises(ValueError):
        db.update_db_path()


def test_noaa_database_still_used_after_many_calls():
    for _ in range(5):
        DB()
    assert "NOAA" in pp.database.get_authorities()
