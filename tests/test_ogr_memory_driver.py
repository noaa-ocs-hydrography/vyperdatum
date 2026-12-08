"""
Issue #56: in-memory OGR vector driver lookup in create_cutline_from_grid.

GDAL >= 3.11 names the driver "MEM"; older GDAL names it "Memory".
These tests need no NOAA grids: they build a tiny synthetic grid.
"""
import numpy as np
import pytest
from osgeo import gdal, ogr, osr

from vyperdatum.utils import raster_utils


gdal.UseExceptions()
REAL_GET_DRIVER = ogr.GetDriverByName


def _make_grid(path, nodata=-32768.0):
    """20x20 geographic grid (NAD83(2011)); left half valid, right half NoData."""
    ds = gdal.GetDriverByName("GTiff").Create(str(path), 20, 20, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((-90.0, 0.01, 0.0, 47.0, 0.0, -0.01))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(6318)
    ds.SetProjection(srs.ExportToWkt())
    arr = np.full((20, 20), nodata, dtype=np.float32)
    arr[:, :10] = 1.5
    band = ds.GetRasterBand(1)
    band.SetNoDataValue(nodata)
    band.WriteArray(arr)
    ds = None
    return str(path)


def test_returns_a_usable_vector_driver():
    drv = raster_utils._ogr_memory_driver()
    ds = drv.CreateDataSource("test_mem")
    assert ds.CreateLayer("layer", geom_type=ogr.wkbPolygon) is not None


def test_falls_back_to_memory_when_mem_is_missing(monkeypatch):
    asked = []

    def old_gdal(name):          # behaves like GDAL < 3.11
        asked.append(name)
        return None if name == "MEM" else REAL_GET_DRIVER(name)

    monkeypatch.setattr(raster_utils.ogr, "GetDriverByName", old_gdal)
    assert raster_utils._ogr_memory_driver() is not None
    assert asked == ["MEM", "Memory"]      # MEM tried first


def test_raises_clear_error_when_no_driver(monkeypatch):
    monkeypatch.setattr(raster_utils.ogr, "GetDriverByName", lambda name: None)
    with pytest.raises(RuntimeError, match="in-memory OGR vector driver"):
        raster_utils._ogr_memory_driver()


def test_cutline_from_small_grid(tmp_path):
    grid = _make_grid(tmp_path / "grid.tif")
    out, pct = raster_utils.create_cutline_from_grid(grid, str(tmp_path / "cut.gpkg"))
    assert out is not None
    assert 45 < pct < 55                    # half the cells are valid

    lyr_ds = ogr.Open(out)
    assert lyr_ds.GetLayer(0).GetFeatureCount() == 1


def test_cutline_raises_instead_of_silently_skipping(monkeypatch, tmp_path):
    """Before the fix a missing driver was caught and returned (None, None)."""
    grid = _make_grid(tmp_path / "grid.tif")
    monkeypatch.setattr(raster_utils.ogr, "GetDriverByName", lambda name: None)
    with pytest.raises(RuntimeError, match="in-memory OGR vector driver"):
        raster_utils.create_cutline_from_grid(grid, str(tmp_path / "cut.gpkg"))
