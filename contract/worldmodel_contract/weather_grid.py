"""Weather by month on squares: the measures held for every half-degree square of the world and every month
(table weather_grids), for the map's "Weather by month" layer and the square card's round chart.

The grid is ERA5's own half-degree grid as the Copernicus Climate Data Store hands it out: 361 rows of
points from 90°N to 90°S and 720 columns from 0° eastwards, each point the middle of a square half a degree
across. Values are kept as whole numbers (int16, value = stored * scale, NO_DATA for none), zlib-compressed,
in bands of BAND_ROWS rows (band 0 the northernmost). year 0 holds each month's 1991-2020 normal.
"""

from __future__ import annotations

CELL = 0.5
WIDTH = 720
HEIGHT = 361
BAND_ROWS = 40
BANDS = (HEIGHT + BAND_ROWS - 1) // BAND_ROWS
NO_DATA = -32768
NORMAL_YEARS = (1991, 2020)
NORMAL_YEAR = 0          # the year column of the normals
NORMAL_NEEDS = 20        # years of 1991-2020 held before a month's normal is worked out
FIRST_YEAR = 1991        # default first year fetched (setting weather_grid_from; ERA5 goes back to 1940)

# id -> what it is. era5: the CDS variable asked for; short: the names it may have in the NetCDF file;
# how: how the monthly mean is turned into the shown figure (sum: a daily mean x days in the month x factor;
# mean: x factor + add; humid: relative humidity from the dew point and the same month's temperature); scale: the stored whole number's step; kind: "amount" (shown as % of normal, dry
# brown to wet blue), "level" (shown as the difference from normal) or "index" (already against usual).
MEASURES: dict[str, dict] = {
    "rain": {"name": "Rain", "unit": "mm", "era5": "total_precipitation", "short": ("tp", "total_precipitation"),
             "how": "sum", "factor": 1000.0, "scale": 1.0, "kind": "amount",
             "about": "Rain and snow together, as water, over the month (ERA5 total precipitation)"},
    "temp": {"name": "Temperature", "unit": "°C", "era5": "2m_temperature", "short": ("t2m", "2t", "2m_temperature"),
             "how": "mean", "factor": 1.0, "add": -273.15, "scale": 0.1, "kind": "level",
             "about": "Mean air temperature 2 m above the ground over the month, day and night"},
    "snow": {"name": "Snow", "unit": "mm", "era5": "snowfall", "short": ("sf", "snowfall"),
             "how": "sum", "factor": 1000.0, "scale": 1.0, "kind": "amount",
             "about": "Snow that fell over the month, as millimetres of water once melted (about a tenth of its depth)"},
    "sun": {"name": "Sunshine", "unit": "hours", "era5": None, "short": ("sund", "sunshine_duration"),
            "how": "sum", "factor": 1 / 3600, "scale": 1.0, "kind": "amount",
            "about": "Hours of bright sunshine over the month (for a clicked square only, from Open-Meteo: the "
                     "ERA5 monthly means on the Copernicus store have no sunshine duration, and asking for it "
                     "got every request rejected)"},
    "soil": {"name": "Soil moisture", "unit": "%", "era5": "volumetric_soil_water_layer_1", "short": ("swvl1", "volumetric_soil_water_layer_1"),
             "how": "mean", "factor": 100.0, "scale": 0.1, "kind": "level",
             "about": "Water in the top 7 cm of soil, as a share of its volume (land only)"},
    "wind": {"name": "Wind", "unit": "km/h", "era5": "10m_wind_speed", "short": ("si10", "10m_wind_speed", "ws10"),
             "how": "mean", "factor": 3.6, "scale": 0.1, "kind": "level",
             "about": "Mean wind speed 10 m above the ground over the month (not gusts)"},
    "humid": {"name": "Humidity", "unit": "%", "era5": "2m_dewpoint_temperature", "short": ("d2m", "2d", "2m_dewpoint_temperature"),
              "how": "humid", "factor": 1.0, "scale": 0.1, "kind": "level",
              "about": "Relative humidity near the ground, worked out from the month's mean dew point and temperature "
                       "(a little lower than the average of hourly humidity)"},
    "drought": {"name": "Drought index", "unit": "index", "era5": None, "short": (), "how": "mean", "factor": 1.0,
                "scale": 0.01, "kind": "index",
                "about": "SPEI over the last 3 months (from the drought source): 0 usual, below -1 drought, "
                         "below -2 extreme drought, above 1 unusually wet"},
}
# Fetched from the ERA5 monthly means (source era5_monthly); "drought" comes from era5_drought's SPEI grids;
# "sun" has no grid (Open-Meteo for a clicked square).
ERA5_MEASURES = tuple(k for k, m in MEASURES.items() if m["era5"])


def row_col(lat: float, lon: float) -> tuple[int, int]:
    """The grid row and column of the square holding a place."""
    r = int(round((90.0 - lat) / CELL))
    c = int(round((lon % 360.0) / CELL)) % WIDTH
    return max(0, min(HEIGHT - 1, r)), c


def centre(row: int, col: int) -> tuple[float, float]:
    """(lat, lon) of a square's middle, lon from -180 to 180."""
    lon = col * CELL
    return 90.0 - row * CELL, lon - 360.0 if lon >= 180 else lon
