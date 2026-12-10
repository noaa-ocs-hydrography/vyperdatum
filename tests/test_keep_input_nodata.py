"""
Tests for keep_input_nodata(), the optional safety net that follows the
"elevation appeared" fix (Xipe, BlueTopo tile BH47F5K6).

A vertical datum change moves heights; it must never create data where the
input has none. The warp fix (UNIFIED_SRC_NODATA=NO, see
test_pipeline_warp_options.py) keeps empty input cells empty. The safety net
checks the result after the warp: for a GeoTIFF on the same pixel grid,
wherever the input elevation is NoData, the output elevation is made NoData
too, and a warning is logged if any cell had to be fixed.

The first tests use tiny synthetic rasters (no NOAA grids). The real-case test
uses the 64 x 64 window of BH47F5K6 around the reported cell
(tests/data/BlueTopo_BH47F5K6_window_c356_r764.tif) and the real NOAA grids;
it is skipped if the sample file is missing.
"""
import inspect
import os

import numpy as np
import pyproj as pp
import pytest
from osgeo import gdal

from vyperdatum import transformer
from vyperdatum.transformer import Transformer
from vyperdatum.utils import raster_utils

gdal.UseExceptions()

SAMPLE = os.path.join(os.path.dirname(__file__), "data",
                      "BlueTopo_BH47F5K6_window_c356_r764.tif")
# The reported cell, (col 388, row 796) in the full tile, sits at (32, 32) in the window.
CELL = (32, 32)


# ----------------------------------------------------------------------------- helpers
def _write_raster(path, arrays, nodata=np.nan, geotransform=(500000.0, 4.0, 0.0, 5000000.0, 0.0, -4.0),
                  names=("Elevation", "Uncertainty", "Contributor")):
    """Write a small float32 GeoTIFF (NAD83 / UTM 11N) with one band per array."""
    h, w = arrays[0].shape
    ds = gdal.GetDriverByName("GTiff").Create(str(path), w, h, len(arrays), gdal.GDT_Float32)
    ds.SetGeoTransform(geotransform)
    ds.SetProjection(pp.CRS("EPSG:26911").to_wkt())
    for i, a in enumerate(arrays, start=1):
        b = ds.GetRasterBand(i)
        b.SetDescription(names[i - 1])
        b.SetNoDataValue(nodata)
        b.WriteArray(a.astype(np.float32))
    ds = None
    return str(path)


def _read_band(path, band=1):
    """Read one band of a raster as float64."""
    ds = gdal.Open(str(path))
    a = ds.GetRasterBand(band).ReadAsArray().astype("float64")
    ds = None
    return a


# ----------------------------------------------------------------------------- 1. synthetic rasters
def test_safety_net_empties_cells_that_were_empty_in_the_input(tmp_path):
    """
    The Xipe case in miniature: one cell is NoData in the input but has a
    value in the output. The safety net sets it back to NoData, reports one
    cell changed, and leaves every other cell exactly as it was.
    """
    z_in = np.full((5, 5), -14.88)
    z_in[2, 3:] = np.nan                       # empty cells on the right of row 2
    z_out = z_in + 625.39
    z_out[2, 3] = 610.50                       # neighbour's value leaked into an empty cell
    src = _write_raster(tmp_path / "in.tif", [z_in])
    dst = _write_raster(tmp_path / "out.tif", [z_out])
    before = _read_band(dst)                   # as stored (float32), before the safety net

    changed = raster_utils.keep_input_nodata(src, dst)

    result = _read_band(dst)
    assert changed == 1
    assert np.isnan(result[2, 3])
    keep = ~np.isnan(z_in)
    assert np.array_equal(result[keep], before[keep])


def test_safety_net_changes_nothing_when_output_is_clean(tmp_path):
    """
    When the output already has NoData wherever the input does (the normal
    case), the safety net changes nothing and reports 0.
    """
    z_in = np.full((4, 4), 1.0)
    z_in[0, 0] = np.nan
    z_out = z_in + 10.0
    src = _write_raster(tmp_path / "in.tif", [z_in])
    dst = _write_raster(tmp_path / "out.tif", [z_out])
    before = _read_band(dst)

    assert raster_utils.keep_input_nodata(src, dst) == 0
    result = _read_band(dst)
    assert np.isnan(result[0, 0])
    assert np.array_equal(result[1:, :], before[1:, :])


def test_safety_net_allows_output_to_lose_data(tmp_path):
    """
    Cells with data in the input may become NoData in the output (outside the
    datum grid's coverage); the safety net never puts data back.
    """
    z_in = np.full((3, 3), 2.0)
    z_out = z_in + 1.0
    z_out[1, 1] = np.nan
    src = _write_raster(tmp_path / "in.tif", [z_in])
    dst = _write_raster(tmp_path / "out.tif", [z_out])

    assert raster_utils.keep_input_nodata(src, dst) == 0
    assert np.isnan(_read_band(dst)[1, 1])


def test_safety_net_uses_each_files_own_nodata_value(tmp_path):
    """
    Works with numeric NoData too, and with different NoData values in the
    input and output: input -9999 means empty; the output gets its own NoData.
    """
    z_in = np.full((3, 3), 5.0)
    z_in[0, 2] = -9999.0
    z_out = np.full((3, 3), 6.0)
    src = _write_raster(tmp_path / "in.tif", [z_in], nodata=-9999.0)
    dst = _write_raster(tmp_path / "out.tif", [z_out], nodata=1000000.0)

    assert raster_utils.keep_input_nodata(src, dst) == 1
    assert _read_band(dst)[0, 2] == 1000000.0


def test_safety_net_finds_the_elevation_band(tmp_path):
    """
    The elevation band is found by its description ("Elevation"), as in
    BlueTopo, even when it is not band 1; other bands are left alone.
    """
    unc = np.full((3, 3), 0.5)
    z_in = np.full((3, 3), 1.0)
    z_in[1, 1] = np.nan
    z_out = z_in + 2.0
    z_out[1, 1] = 9.0
    names = ("Uncertainty", "Elevation")
    src = _write_raster(tmp_path / "in.tif", [unc, z_in], names=names)
    dst = _write_raster(tmp_path / "out.tif", [unc, z_out], names=names)

    assert raster_utils.keep_input_nodata(src, dst) == 1
    assert np.isnan(_read_band(dst, band=2)[1, 1])
    assert np.array_equal(_read_band(dst, band=1), unc)


def test_safety_net_skips_a_different_grid(tmp_path):
    """
    If input and output are not on the same pixel grid (different size or
    position), cells cannot be matched one to one, so nothing is changed.
    """
    z_in = np.full((3, 3), np.nan)
    z_out = np.full((3, 3), 1.0)
    src = _write_raster(tmp_path / "in.tif", [z_in])
    dst = _write_raster(tmp_path / "out.tif", [z_out],
                        geotransform=(500004.0, 4.0, 0.0, 5000000.0, 0.0, -4.0))
    before = _read_band(dst)

    assert raster_utils.keep_input_nodata(src, dst) == 0
    assert np.array_equal(_read_band(dst), before)


def test_transform_raster_calls_the_safety_net():
    """
    transform_raster calls keep_input_nodata() after the warp, so the check
    cannot be dropped by accident later.
    """
    assert "keep_input_nodata(" in inspect.getsource(Transformer.transform_raster)


# ----------------------------------------------------------------------------- 2. real case
@pytest.mark.skipif(not os.path.exists(SAMPLE), reason="sample tile not in tests/data")
@pytest.mark.parametrize("with_warp_fix, cells_fixed", [(True, [0]), (False, [1])],
                         ids=["with_warp_fix", "without_warp_fix"])
def test_real_case_safety_net(tmp_path, monkeypatch, with_warp_fix, cells_fixed):
    """
    The Xipe sample run through transform_raster, recording how many cells the
    safety net had to fix.

    with_warp_fix: GDAL already keeps cell (32, 32) empty, so the safety net
    has nothing to fix (0).
    without_warp_fix: UNIFIED_SRC_NODATA=NO is removed (GDAL's behaviour
    before the fix), GDAL fills cell (32, 32), and the safety net must set it
    back to NoData (1). This proves the safety net really runs on a real
    transform (same pixel grid), and is not skipped.

    In both cases the final output has no data where the input has none.
    """
    calls = []
    real_check = raster_utils.keep_input_nodata

    def spy(input_file, output_file):
        n = real_check(input_file, output_file)
        calls.append(n)
        return n
    monkeypatch.setattr(transformer, "keep_input_nodata", spy)

    if not with_warp_fix:
        real_options = transformer.pipeline_warp_options
        monkeypatch.setattr(transformer, "pipeline_warp_options",
                            lambda v_shift: [o for o in real_options(v_shift)
                                             if o != "UNIFIED_SRC_NODATA=NO"])

    out = tmp_path / "out.tif"
    tf = Transformer(crs_from="EPSG:26911+NOAA:101", crs_to="EPSG:26911+EPSG:5703")
    assert tf.transform_raster(input_file=SAMPLE, output_file=str(out),
                               overview=False, vdatum_check=False)

    assert calls == cells_fixed
    z_in, z_out = _read_band(SAMPLE), _read_band(out)
    appeared = np.argwhere(np.isnan(z_in) & ~np.isnan(z_out))
    assert len(appeared) == 0, f"NoData cells got data at (row, col): {appeared.tolist()}"
    assert np.isnan(z_out[CELL[1], CELL[0]])
