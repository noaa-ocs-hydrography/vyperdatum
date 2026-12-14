"""
Tests for the NAD83 route of the automatic transformation steps (nwld_NAD832011_steps).

Background: for a NAD83 projected CRS (e.g. NAD83 / UTM, EPSG:269xx) the input side goes
h0 -> EPSG:4269 (map projection only, NAD83 treated as NAD83(2011)), but the output side always
went EPSG:6318 -> h1. PROJ then adds a NAD83(2011) -> NAD83 datum shift (four NADCON5 grids) on
the way out only, so a vertical-only transform moved x/y (0.17-0.94 m measured at five places in
CONUS) and failed where the NADCON5 grids have no data (offshore, west of 125 W).

The fix: when the horizontal CRS does not change (and it is not WGS 84 or NAD27 based, which are
shifted explicitly on the input side), the last step starts from h1's own geodetic CRS.

The step tests need no grids. The point and raster tests use the real NOAA grids and are skipped
when they cannot be used.
"""
import math
import os

import numpy as np
import pyproj as pp
import pytest
from osgeo import gdal

from vyperdatum.pipeline import nwld_NAD832011_steps
from vyperdatum.transformer import Transformer
from vyperdatum.utils import crs_utils

gdal.UseExceptions()

SAMPLE = os.path.join(os.path.dirname(__file__), "data",
                      "BlueTopo_BH47F5K6_window_c356_r764.tif")


def _steps(crs_from, crs_to):
    h0, v0 = crs_utils.crs_components(pp.CRS(crs_from))
    h1, v1 = crs_utils.crs_components(pp.CRS(crs_to))
    return nwld_NAD832011_steps(h0, v0, h1, v1)


# ----------------------------------------------------------------------------- 1. steps
@pytest.mark.parametrize("crs_from, crs_to, last_step", [
    # BlueTopo case: NAD83 / UTM 11N + hydroid -> same UTM + NAVD88
    ("EPSG:26911+NOAA:101", "EPSG:26911+EPSG:5703",
     {"crs_from": "EPSG:4269", "crs_to": "EPSG:26911", "v_shift": False}),
    # NAD83 / UTM 10N ellipsoidal -> same UTM + NAVD88
    ("EPSG:26910", "EPSG:26910+EPSG:5703",
     {"crs_from": "EPSG:4269", "crs_to": "EPSG:26910", "v_shift": False}),
])
def test_same_nad83_crs_leaves_without_datum_shift(crs_from, crs_to, last_step):
    """
    Same NAD83 projected CRS in and out: the last step starts from EPSG:4269, mirroring the
    first step, so no NAD83(2011) -> NAD83 datum shift is added. The steps are still valid.
    """
    steps = _steps(crs_from, crs_to)
    assert steps[0]["crs_to"] == "EPSG:4269"
    assert steps[-1] == last_step
    assert crs_utils.validate_transform_steps_dict(steps)


@pytest.mark.parametrize("crs_from, crs_to, expected", [
    # NAD83(2011) / UTM 11N: already projection only, unchanged
    ("EPSG:6340+NOAA:101", "EPSG:6340+EPSG:5703",
     [{"crs_from": "EPSG:6340", "crs_to": "EPSG:6318", "v_shift": False},
      {"crs_from": "EPSG:6318+NOAA:101", "crs_to": "EPSG:6318+EPSG:5703", "v_shift": True},
      {"crs_from": "EPSG:6318", "crs_to": "EPSG:6340", "v_shift": False}]),
    # WGS 84 / UTM 11N: explicit route through EPSG:9755 on both sides, unchanged
    ("EPSG:32611+EPSG:5703", "EPSG:32611+NOAA:101",
     [{"crs_from": "EPSG:32611", "crs_to": "EPSG:9755", "v_shift": False},
      {"crs_from": "EPSG:9755", "crs_to": "EPSG:6318", "v_shift": False},
      {"crs_from": "EPSG:6318+EPSG:5703", "crs_to": "EPSG:6318+NOAA:101", "v_shift": True},
      {"crs_from": "EPSG:6318", "crs_to": "EPSG:9755", "v_shift": False},
      {"crs_from": "EPSG:9755", "crs_to": "EPSG:32611", "v_shift": False}]),
    # NAD27 / UTM 18N: explicit NADCON5 on both sides, unchanged
    ("EPSG:26718+EPSG:5702", "EPSG:26718+EPSG:7968",
     [{"crs_from": "EPSG:26718", "crs_to": "EPSG:6318", "v_shift": False},
      {"crs_from": "EPSG:6318+EPSG:5702", "crs_to": "EPSG:6318+EPSG:7968", "v_shift": False},
      {"crs_from": "EPSG:6318", "crs_to": "EPSG:26718", "v_shift": False}]),
    # Different horizontal CRS out: unchanged (a horizontal change was asked for)
    ("EPSG:26911+NOAA:101", "EPSG:6340+EPSG:5703",
     [{"crs_from": "EPSG:26911", "crs_to": "EPSG:4269", "v_shift": False},
      {"crs_from": "EPSG:6318+NOAA:101", "crs_to": "EPSG:6318+EPSG:5703", "v_shift": True},
      {"crs_from": "EPSG:6318", "crs_to": "EPSG:6340", "v_shift": False}]),
    ("EPSG:6340+NOAA:101", "EPSG:26911+EPSG:5703",
     [{"crs_from": "EPSG:6340", "crs_to": "EPSG:6318", "v_shift": False},
      {"crs_from": "EPSG:6318+NOAA:101", "crs_to": "EPSG:6318+EPSG:5703", "v_shift": True},
      {"crs_from": "EPSG:6318", "crs_to": "EPSG:26911", "v_shift": False}]),
])
def test_other_routes_unchanged(crs_from, crs_to, expected):
    """
    Routes the fix must not touch: NAD83(2011) CRSs, WGS 84, NAD27, and any change to a
    different horizontal CRS keep exactly the steps they had before.
    """
    assert _steps(crs_from, crs_to) == expected


# ----------------------------------------------------------------------------- 2. real grids
def _window_centre():
    ds = gdal.Open(SAMPLE)
    gt = ds.GetGeoTransform()
    x = gt[0] + gt[1] * ds.RasterXSize / 2
    y = gt[3] + gt[5] * ds.RasterYSize / 2
    ds = None
    return x, y


@pytest.mark.skipif(not os.path.exists(SAMPLE), reason="sample tile not in tests/data")
def test_vertical_only_transform_keeps_xy():
    """
    A vertical-only point transform (NAD83 / UTM 11N + hydroid -> NAVD88, automatic steps)
    returns x/y unchanged. Before the fix they moved by about 0.17 m at this place.
    Skipped if the grids give no height (not available).
    """
    x0, y0 = _window_centre()
    tf = Transformer(crs_from="EPSG:26911+NOAA:101", crs_to="EPSG:26911+EPSG:5703")
    ok, x, y, z = tf.transform_points(np.array([x0]), np.array([y0]), np.array([0.0]), always_xy=True)
    if not (ok and math.isfinite(z[0])):
        pytest.skip("hydroid / GEOID18 grids not available")
    assert abs(x[0] - x0) < 1e-6 and abs(y[0] - y0) < 1e-6, (
        f"x/y moved by ({x[0] - x0:.3f}, {y[0] - y0:.3f}) m in a vertical-only transform")


@pytest.mark.skipif(not os.path.exists(SAMPLE), reason="sample tile not in tests/data")
def test_raster_pipeline_has_no_nadcon5(tmp_path, caplog):
    """
    The real BH47F5K6 window (NAD83 / UTM 11N + hydroid -> NAVD88) is transformed with a
    pipeline that contains no NADCON5 grid. Before the fix it contained four.
    """
    out = tmp_path / "out.tif"
    tf = Transformer(crs_from="EPSG:26911+NOAA:101", crs_to="EPSG:26911+EPSG:5703")
    ok = tf.transform_raster(input_file=SAMPLE, output_file=str(out),
                             overview=False, vdatum_check=False)
    if not ok:
        pytest.skip("transform not possible here (grids not available)")
    logged = [r.getMessage() for r in caplog.records if "Concatenated PROJ pipeline" in r.getMessage()]
    assert logged, "pipeline was not logged"
    assert "nadcon5" not in logged[-1]
