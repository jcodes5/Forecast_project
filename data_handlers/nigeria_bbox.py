"""
Nigeria geographic bounding boxes for weather data cropping.

All coordinates in decimal degrees, WGS84.
Lat: -90 to 90, Lon: -180 to 180 (or 0 to 360 where noted)
"""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class BBox:
    """Bounding box in lat/lon (decimal degrees)."""
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float

    def to_dict(self) -> dict:
        return {
            "lat_min": self.lat_min,
            "lat_max": self.lat_max,
            "lon_min": self.lon_min,
            "lon_max": self.lon_max,
        }

    def contains(self, lat: float, lon: float) -> bool:
        """Check if a point is inside the bbox (handles lon wrap)."""
        # Normalize longitude to -180..180
        if lon > 180:
            lon = lon - 360
        return (self.lat_min <= lat <= self.lat_max and
                self.lon_min <= lon <= self.lon_max)


# Nigeria full extent (generous margins for context)
NIGERIA = BBox(
    lat_min=3.0,     # South of Lagos (~4.5N) - includes Gulf of Guinea
    lat_max=15.0,    # North of Sokoto/Kano (~13.5N) - includes Niger border
    lon_min=1.5,     # West of Lagos (~3.5E) - includes Benin border
    lon_max=15.5,    # East of Maiduguri (~13.5E) - includes Cameroon/Chad borders
)

# Kogi State focus area (Niger-Benue confluence)
KOGI = BBox(
    lat_min=6.3,
    lat_max=8.8,
    lon_min=5.2,
    lon_max=7.8,
)

# Major Nigerian cities for point forecasts
NIGERIA_CITIES = {
    "abuja":       (9.08,  7.40),
    "lagos":       (6.52,  3.38),
    "kano":        (12.00, 8.52),
    "ibadan":      (7.38,  3.89),
    "port_harcourt": (4.82,  7.01),
    "benin_city":  (6.33,  5.62),
    "kaduna":      (10.52, 7.44),
    "jos":         (9.92,  8.89),
    "ilorin":      (8.48,  4.55),
    "enugu":       (6.45,  7.50),
    "abia":        (5.45,  7.52),
    "calabar":     (4.95,  8.33),
    "warri":       (5.52,  5.75),
    "sokoto":      (13.06, 5.24),
    "maiduguri":   (11.85, 13.16),
    "yola":        (9.20,  12.48),
    "bauchi":      (10.31, 9.84),
    "gombe":       (10.29, 11.17),
    "damaturu":    (11.75, 11.97),
    "jalingo":     (8.89,  11.37),
    "makurdi":     (7.73,  8.53),
    "lokoja":      (7.80,  6.74),   # Kogi capital - Niger/Benue confluence
    "okene":       (7.55,  6.23),   # Kogi
    "idah":        (7.10,  6.75),   # Kogi
    "anke":        (7.93,  6.55),   # Kogi (Ajaokuta)
}



# Kogi towns used by the precipitation outlook table.
KOGI_TOWNS = {
    "lokoja": {"name": "Lokoja", "lat": 7.80, "lon": 6.74},
    "okene": {"name": "Okene", "lat": 7.55, "lon": 6.23},
    "idah": {"name": "Idah", "lat": 7.10, "lon": 6.75},
    "kabba": {"name": "Kabba", "lat": 7.83, "lon": 6.07},
    "ankpa": {"name": "Ankpa", "lat": 7.37, "lon": 7.63},
    "ajaokuta": {"name": "Ajaokuta", "lat": 7.56, "lon": 6.65},
}

def get_bbox(name: Literal["nigeria", "kogi"] = "nigeria") -> BBox:
    """Get a named bounding box."""
    if name == "nigeria":
        return NIGERIA
    elif name == "kogi":
        return KOGI
    else:
        raise ValueError(f"Unknown bbox: {name}. Choose 'nigeria' or 'kogi'")


def nigeria_grid_indices(grid_spacing: float = 0.25) -> tuple[slice, slice]:
    """
    Return slice indices for Nigeria bbox on a regular 0.25 degree global grid.

    GFS/ECMWF 0.25 degree grid:
    - Lat: 90.0, 89.75, ..., -90.0 (721 points, descending)
    - Lon: 0.0, 0.25, ..., 359.75 (1440 points, ascending 0-360)

    Returns (lat_slice, lon_slice) for numpy array indexing.
    """
    # Latitude indices (descending: 90 -> -90)
    lat_start = int(round((90.0 - NIGERIA.lat_max) / grid_spacing))
    lat_end = int(round((90.0 - NIGERIA.lat_min) / grid_spacing)) + 1  # inclusive
    lat_slice = slice(lat_start, lat_end)

    # Longitude indices (0-360)
    # Convert our -180..180 bbox to 0..360
    lon_min_360 = NIGERIA.lon_min if NIGERIA.lon_min >= 0 else NIGERIA.lon_min + 360
    lon_max_360 = NIGERIA.lon_max if NIGERIA.lon_max >= 0 else NIGERIA.lon_max + 360

    lon_start = int(round(lon_min_360 / grid_spacing))
    lon_end = int(round(lon_max_360 / grid_spacing)) + 1
    lon_slice = slice(lon_start, lon_end)

    return lat_slice, lon_slice


def kogi_grid_indices(grid_spacing: float = 0.25) -> tuple[slice, slice]:
    """Same as nigeria_grid_indices but for Kogi bbox."""
    lat_start = int(round((90.0 - KOGI.lat_max) / grid_spacing))
    lat_end = int(round((90.0 - KOGI.lat_min) / grid_spacing)) + 1

    lon_min_360 = KOGI.lon_min if KOGI.lon_min >= 0 else KOGI.lon_min + 360
    lon_max_360 = KOGI.lon_max if KOGI.lon_max >= 0 else KOGI.lon_max + 360

    lon_start = int(round(lon_min_360 / grid_spacing))
    lon_end = int(round(lon_max_360 / grid_spacing)) + 1

    return slice(lat_start, lat_end), slice(lon_start, lon_end)