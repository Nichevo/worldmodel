import numpy as np
import pytest

from worldmodel_contract.geo import km, km_np, nm


def test_km_known_distances():
    # Auckland to Wellington is about 494 km; London to New York about 5,570 km.
    assert km(-36.85, 174.76, -41.29, 174.78) == pytest.approx(494, abs=5)
    assert km(51.51, -0.13, 40.71, -74.01) == pytest.approx(5570, abs=15)
    assert km(10, 20, 10, 20) == 0


def test_order_is_lat_first():
    # Swapping lat and lon gives a different answer, so callers must keep the order.
    assert km(0, 90, 0, 0) == pytest.approx(10007.5, abs=1)
    assert km(90, 0, 0, 0) == pytest.approx(10007.5, abs=1)
    assert km(-36.85, 174.76, -41.29, 174.78) != pytest.approx(km(174.76, -36.85, 174.78, -41.29), abs=1)


def test_across_date_line_and_nm():
    assert km(0, 179.5, 0, -179.5) == pytest.approx(111.2, abs=0.5)
    assert nm(0, 0, 1, 0) == pytest.approx(60.0, abs=0.1)


def test_numpy_matches():
    lats = np.array([-36.85, 51.51])
    lons = np.array([174.76, -0.13])
    got = km_np(lats, lons, -41.29, 174.78)
    assert got[0] == pytest.approx(km(-36.85, 174.76, -41.29, 174.78))
    assert got[1] == pytest.approx(km(51.51, -0.13, -41.29, 174.78))
