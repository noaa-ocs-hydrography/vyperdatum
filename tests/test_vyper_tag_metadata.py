"""
Tests for the Vyperdatum_Metadata tag written to output rasters.

Katrina found internal paths in Xipe products: the tag's "pyproj_versions"
field held the full pyproj.show_versions() printout, whose "data dir" line
listed the vyper_grids network folder several times, plus the user data dir,
the Python executable and the machine name. These tests recreate that
situation (real Xipe pipeline, data dir with the grids folder repeated) and
check that the tag now holds version numbers only.

No transform is run and no NOAA grid is read: a tiny raster is tagged directly.
"""
import contextlib
import io
import json
import os
import platform
import sys

import numpy as np
import pyproj as pp
import pytest
from osgeo import gdal

from vyperdatum.enums import PROJDB
from vyperdatum.utils import raster_utils

gdal.UseExceptions()

# Pipeline, steps and target CRS exactly as logged for the Xipe product
# BlueTopo BH47F5K6 (NAD83 UTM 11N + hydroid -> NAVD88), vyperdatum 0.3.60.
XIPE_PIPELINE = (
    "+proj=pipeline    +step +inv +proj=utm +zone=11 +ellps=GRS80  "
    "+step +proj=unitconvert +xy_in=rad +xy_out=deg  +step +proj=axisswap +order=2,1   "
    "+step +proj=axisswap +order=2,1  +step +proj=unitconvert +xy_in=deg +xy_out=rad  "
    "+step +proj=vgridshift        "
    "+grids=us_noaa_nos_underkeel_hydroid-NAD83(2011)_2010.0_(nwldatum_4.7.0_20240621).tif"
    "        +multiplier=1  +step +inv +proj=vgridshift +grids=us_noaa_g2018u0.tif +multiplier=1  "
    "+step +proj=unitconvert +xy_in=rad +xy_out=deg  +step +proj=axisswap +order=2,1   "
    "+step +proj=axisswap +order=2,1  +step +proj=unitconvert +xy_in=deg +xy_out=rad  "
    "+step +inv +proj=gridshift +no_z_transform        "
    "+grids=us_noaa_nadcon5_nad83_2007_nad83_2011_conus.tif  "
    "+step +inv +proj=gridshift +no_z_transform        "
    "+grids=us_noaa_nadcon5_nad83_fbn_nad83_2007_conus.tif  "
    "+step +inv +proj=gridshift +no_z_transform        "
    "+grids=us_noaa_nadcon5_nad83_harn_nad83_fbn_conus.tif  "
    "+step +inv +proj=gridshift        +grids=us_noaa_nadcon5_nad83_1986_nad83_harn_conus.tif  "
    "+step +proj=utm +zone=11 +ellps=GRS80"
)
XIPE_STEPS = [
    {"crs_from": "EPSG:26911", "crs_to": "EPSG:4269", "v_shift": False},
    {"crs_from": "EPSG:6318+NOAA:101", "crs_to": "EPSG:6318+EPSG:5703", "v_shift": True},
    {"crs_from": "EPSG:6318", "crs_to": "EPSG:26911", "v_shift": False},
]
XIPE_CRS_TO = "EPSG:26911+EPSG:5703"

GRIDS_DIR = PROJDB.DIR.value          # the vyper_grids folder (VYPER_GRIDS)


@pytest.fixture
def xipe_like_data_dir():
    """
    Put PROJ's data dir in the state seen in the Xipe product: the grids
    folder repeated five times in front of the original entries.
    The original data dir is restored afterwards.
    """
    saved = pp.datadir.get_data_dir()
    pp.datadir.set_data_dir(os.pathsep.join([GRIDS_DIR] * 5 + [saved]))
    yield
    pp.datadir.set_data_dir(saved)


def _tiny_raster(path):
    """Write a 4 x 4 single-band GeoTIFF in NAD83 / UTM 11N and return its path."""
    ds = gdal.GetDriverByName("GTiff").Create(str(path), 4, 4, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((539130.0, 4.0, 0.0, 5316506.0, 0.0, -4.0))
    ds.SetProjection(pp.CRS("EPSG:26911").to_wkt())
    ds.GetRasterBand(1).WriteArray(np.zeros((4, 4), dtype=np.float32))
    ds = None
    return str(path)


def _read_tag(raster):
    """Return the Vyperdatum_Metadata tag of `raster` as a dict."""
    ds = gdal.Open(raster)
    raw = ds.GetMetadataItem("Vyperdatum_Metadata")
    ds = None
    return json.loads(raw)


def _all_text(value):
    """Every string inside a (nested) metadata value, joined, lower-cased."""
    if isinstance(value, dict):
        return " ".join(_all_text(v) for v in value.values())
    if isinstance(value, list):
        return " ".join(_all_text(v) for v in value)
    return str(value).lower()


def _spellings(path):
    """The ways a folder can be written: as given, with / and with \\ separators."""
    p = os.path.normpath(path).rstrip("\\/").lower()
    return {p, p.replace("\\", "/"), p.replace("/", "\\")}


def test_setup_matches_the_xipe_leak(xipe_like_data_dir):
    """
    Control: with this data dir, pyproj.show_versions() (what the old code
    stored) does print the grids folder, so the tests below check the real
    problem, not a made-up one.
    """
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        pp.show_versions()
    printed = out.getvalue().lower()
    assert any(s in printed for s in _spellings(GRIDS_DIR))


def test_tag_has_no_data_dir_paths(tmp_path, xipe_like_data_dir):
    """
    Tag a raster with the real Xipe pipeline, steps and CRS while the data dir
    holds the grids folder five times: no spelling of that folder may appear
    anywhere in the metadata.
    """
    raster = _tiny_raster(tmp_path / "tiny.tif")
    raster_utils.add_vyper_tag(raster, XIPE_PIPELINE, pp.CRS(XIPE_CRS_TO), XIPE_STEPS)
    text = _all_text(_read_tag(raster))
    for spelling in _spellings(GRIDS_DIR):
        assert spelling not in text


def test_tag_has_no_host_details(tmp_path, xipe_like_data_dir):
    """
    The other parts of the old printout are gone too: the Python executable
    path, the machine description and the printout's own labels.
    """
    raster = _tiny_raster(tmp_path / "tiny.tif")
    raster_utils.add_vyper_tag(raster, XIPE_PIPELINE, pp.CRS(XIPE_CRS_TO), XIPE_STEPS)
    text = _all_text(_read_tag(raster))
    for spelling in _spellings(sys.executable):
        assert spelling not in text
    assert platform.platform().lower() not in text
    for label in ("data dir", "user_data_dir", "executable", "machine"):
        assert label not in text


def test_pyproj_versions_is_version_numbers(tmp_path, xipe_like_data_dir):
    """
    "pyproj_versions" keeps its name but is now a small dict of version
    numbers matching what is installed.
    """
    raster = _tiny_raster(tmp_path / "tiny.tif")
    raster_utils.add_vyper_tag(raster, XIPE_PIPELINE, pp.CRS(XIPE_CRS_TO), XIPE_STEPS)
    versions = _read_tag(raster)["pyproj_versions"]
    assert set(versions) == {"vyperdatum", "pyproj", "proj", "gdal", "epsg_database"}
    assert versions["pyproj"] == pp.__version__
    assert versions["proj"] == pp.proj_version_str
    assert versions["gdal"] == gdal.__version__


def test_other_fields_unchanged(tmp_path, xipe_like_data_dir):
    """
    Only "pyproj_versions" changed: the same fields are written, and the
    pipeline and steps are stored exactly as given (grid names only, as in Xipe).
    """
    raster = _tiny_raster(tmp_path / "tiny.tif")
    raster_utils.add_vyper_tag(raster, XIPE_PIPELINE, pp.CRS(XIPE_CRS_TO), XIPE_STEPS)
    meta = _read_tag(raster)
    assert set(meta) == {"description", "vyperdatum_version", "steps", "proj_pipeline",
                         "wkt", "crs_horizontal", "crs_vertical", "pyproj_versions"}
    assert meta["proj_pipeline"] == XIPE_PIPELINE
    assert meta["steps"] == XIPE_STEPS
    assert meta["crs_horizontal"] == "EPSG:26911"
    assert meta["crs_vertical"] == "EPSG:5703"
