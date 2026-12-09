"""
Tests for the Vyperdatum_Metadata tag written to output rasters.

The metadata ships with products, so it must not contain file-system paths,
host names or executable locations (previously the full
`pyproj.show_versions()` printout was written, including PROJ's data dir,
the user data dir, the Python executable and the machine name).

No NOAA grids are needed: a tiny synthetic raster is tagged directly.
"""
import json
import re

import numpy as np
import pyproj as pp
import pytest
from osgeo import gdal

from vyperdatum.utils import raster_utils

gdal.UseExceptions()

# anything that looks like a file-system path; web links are allowed
PATH_RE = re.compile(r"//[A-Za-z0-9]|\\\\|[A-Za-z]:[\\/]|/opt/|/home/|/usr/|/mnt/|/app/")
URL_RE = re.compile(r"https?://\S+")


def _paths_in(text: str) -> list:
    return PATH_RE.findall(URL_RE.sub("<url>", text))


def _tiny_raster(path):
    ds = gdal.GetDriverByName("GTiff").Create(str(path), 4, 4, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((539130.0, 4.0, 0.0, 5316506.0, 0.0, -4.0))
    ds.SetProjection(pp.CRS("EPSG:26911").to_wkt())
    ds.GetRasterBand(1).WriteArray(np.zeros((4, 4), dtype=np.float32))
    ds = None
    return str(path)


def test_software_versions_are_versions_only():
    v = raster_utils.software_versions()
    assert set(v) == {"vyperdatum", "pyproj", "proj", "gdal", "epsg_database"}
    assert v["pyproj"] == pp.__version__
    assert v["proj"] == pp.proj_version_str
    assert v["gdal"] == gdal.__version__
    assert _paths_in(json.dumps(v)) == []


@pytest.mark.parametrize("pipe, expected", [
    ("+step +proj=vgridshift +grids=us_noaa_g2018u0.tif +multiplier=1",
     "+step +proj=vgridshift +grids=us_noaa_g2018u0.tif +multiplier=1"),
    ("+step +proj=vgridshift +grids=/opt/grids/us_noaa_g2018u0.tif +multiplier=1",
     "+step +proj=vgridshift +grids=us_noaa_g2018u0.tif +multiplier=1"),
    (r"+step +proj=vgridshift +grids=\\OCS-S-HyperV17\NBS_Store2\vyper_grids\x(1).tif",
     "+step +proj=vgridshift +grids=x(1).tif"),
    (r"+grids=C:\grids\a.tif +step +grids=b.tif", "+grids=a.tif +step +grids=b.tif"),
    ("", ""),
])
def test_strip_grid_folders(pipe, expected):
    assert raster_utils.strip_grid_folders(pipe) == expected


def test_vyper_tag_has_no_paths(tmp_path):
    raster = _tiny_raster(tmp_path / "tiny.tif")
    pipe = ("+proj=pipeline +step +inv +proj=utm +zone=11 +ellps=GRS80 "
            "+step +proj=vgridshift +grids=/opt/grids/us_noaa_g2018u0.tif +multiplier=1 "
            "+step +proj=utm +zone=11 +ellps=GRS80")
    steps = [{"crs_from": "EPSG:26911", "crs_to": "EPSG:26911", "v_shift": False}]

    raster_utils.add_vyper_tag(raster, pipe, pp.CRS("EPSG:26911+EPSG:5703"), steps)

    ds = gdal.Open(raster)
    raw = ds.GetMetadataItem("Vyperdatum_Metadata")
    ds = None
    meta = json.loads(raw)

    # same fields as before; pyproj_versions is now a small dict of versions
    assert set(meta) == {"description", "vyperdatum_version", "steps", "proj_pipeline",
                         "wkt", "crs_horizontal", "crs_vertical", "pyproj_versions"}
    assert isinstance(meta["pyproj_versions"], dict)
    assert "+grids=us_noaa_g2018u0.tif" in meta["proj_pipeline"]

    # nothing path-like anywhere, and none of the old show_versions() lines
    assert _paths_in(raw) == []
    for leaked in ("data dir", "user_data_dir", "executable", "machine"):
        assert leaked not in raw
