"""
Tests for the "elevation appeared" fix (Xipe, BlueTopo tile BH47F5K6).

Background: in vyperdatum's first GDAL warp (Pass 1), GDAL by default decides
which input cells are empty across all bands at once ("unified" NoData). Near
the edge of the hydroid grid, where PROJ cannot compute some points, this let
GDAL fill an empty input cell with its neighbour's value: cell (col 388,
row 796) was NoData in the input and 610.50 in the output.

The fix: pipeline_warp_options() adds UNIFIED_SRC_NODATA=NO, so GDAL checks
NoData band by band and empty input cells stay empty.

The option tests need no data or NOAA grids.
The real-case test uses a 64 x 64 window of BH47F5K6 around the reported cell
(tests/data/BlueTopo_BH47F5K6_window_c356_r764.tif) and the real NOAA grids;
it is skipped if the sample file is missing.
"""
import inspect
import os

import numpy as np
import pytest
from osgeo import gdal

from vyperdatum import transformer
from vyperdatum.transformer import Transformer

gdal.UseExceptions()

SAMPLE = os.path.join(os.path.dirname(__file__), "data",
                      "BlueTopo_BH47F5K6_window_c356_r764.tif")
# The reported cell, (col 388, row 796) in the full tile, sits at (32, 32) in the window.
CELL = (32, 32)


# ----------------------------------------------------------------------------- helpers
def _read_band(path, band=1):
    """Read one band of a raster as float64."""
    ds = gdal.Open(str(path))
    a = ds.GetRasterBand(band).ReadAsArray().astype("float64")
    ds = None
    return a


# ----------------------------------------------------------------------------- 1. warp options
@pytest.mark.parametrize("v_shift", [True, False])
def test_nodata_is_checked_per_band(v_shift):
    """
    The fix: UNIFIED_SRC_NODATA=NO is always in the warp options, with or
    without a vertical shift, so GDAL judges NoData band by band.
    """
    assert "UNIFIED_SRC_NODATA=NO" in transformer.pipeline_warp_options(v_shift)


@pytest.mark.parametrize("v_shift", [True, False])
def test_existing_options_are_kept(v_shift):
    """
    The options vyperdatum used before the fix are still there
    (sampling every point when choosing the source window).
    """
    options = transformer.pipeline_warp_options(v_shift)
    assert "SAMPLE_GRID=YES" in options
    assert "SAMPLE_STEPS=ALL" in options


def test_vertical_shift_option_only_when_heights_change():
    """
    APPLY_VERTICAL_SHIFT=YES is added only when the pipeline changes heights,
    exactly as before the fix.
    """
    assert "APPLY_VERTICAL_SHIFT=YES" in transformer.pipeline_warp_options(True)
    assert "APPLY_VERTICAL_SHIFT=YES" not in transformer.pipeline_warp_options(False)


def test_options_list_is_new_each_call():
    """
    Each call returns a fresh list, so a caller adding an option cannot change
    the options used by a later transform.
    """
    first = transformer.pipeline_warp_options(True)
    first.append("EXTRA=1")
    assert "EXTRA=1" not in transformer.pipeline_warp_options(True)


def test_transform_raster_uses_these_options():
    """
    transform_raster builds its warp options with pipeline_warp_options(), so
    the fix cannot be dropped by accident later.
    """
    source = inspect.getsource(Transformer.transform_raster)
    assert "pipeline_warp_options(v_shift)" in source


# ----------------------------------------------------------------------------- 2. real case
@pytest.mark.skipif(not os.path.exists(SAMPLE), reason="sample tile not in tests/data")
def test_real_case_no_data_appears(tmp_path):
    """
    The Xipe case itself: a 64 x 64 window of BlueTopo BH47F5K6 (NAD83 UTM 11N +
    hydroid -> NAVD88, default steps, real NOAA grids). Before the fix, the cell
    at (32, 32), NoData in the input, came out as 610.50. Now no NoData input
    cell may have data in the output.
    """
    out = tmp_path / "out.tif"
    tf = Transformer(crs_from="EPSG:26911+NOAA:101", crs_to="EPSG:26911+EPSG:5703")
    assert tf.transform_raster(input_file=SAMPLE, output_file=str(out),
                               overview=False, vdatum_check=False)

    z_in, z_out = _read_band(SAMPLE), _read_band(out)
    appeared = np.argwhere(np.isnan(z_in) & ~np.isnan(z_out))
    assert len(appeared) == 0, f"NoData cells got data at (row, col): {appeared.tolist()}"
    assert np.isnan(z_out[CELL[1], CELL[0]])
