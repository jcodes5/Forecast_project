"""Regression tests for scientific correctness and run consistency."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

import download_gfs
import tile_server
from data_handlers import preprocess_ecmwf


class ApcpSelectionTests(unittest.TestCase):
    def test_accumulation_window_parses_hours_and_days(self) -> None:
        self.assertEqual(
            download_gfs.accumulation_window(
                "596:1:d=2026081018:APCP:surface:0-9 hour acc fcst:"
            ),
            (0, 9),
        )
        self.assertEqual(
            download_gfs.accumulation_window(
                "596:1:d=2026081018:APCP:surface:0-1 day acc fcst:"
            ),
            (0, 24),
        )

    def test_apcp_prefers_since_init_window(self) -> None:
        lines = [
            "595:0:d=2026081018:APCP:surface:6-9 hour acc fcst:",
            "596:100:d=2026081018:APCP:surface:0-9 hour acc fcst:",
            "597:200:d=2026081018:TMP:2 m above ground:9 hour fcst:",
        ]
        start, end = download_gfs.find_message_byte_range(
            lines, "APCP", "surface", forecast_hour=9
        )
        self.assertEqual((start, end), (100, 199))

    def test_apcp_rejects_short_window_only(self) -> None:
        lines = [
            "595:0:d=2026081018:APCP:surface:6-9 hour acc fcst:",
            "596:100:d=2026081018:TMP:2 m above ground:9 hour fcst:",
        ]
        with self.assertRaises(ValueError):
            download_gfs.find_message_byte_range(
                lines, "APCP", "surface", forecast_hour=9
            )


class SamplingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.meta = {
            "lat_min": 0.0,
            "lat_max": 4.0,
            "lon_min": 0.0,
            "lon_max": 4.0,
        }

    def test_nearest_grid_cell(self) -> None:
        row, col, grid_lat, grid_lon = tile_server.nearest_grid_cell(
            self.meta, 2.4, 2.6, (5, 5)
        )
        self.assertEqual((row, col), (2, 3))
        self.assertEqual((grid_lat, grid_lon), (2.0, 3.0))

    def test_sample_grid_uses_nearest_cell(self) -> None:
        data = np.arange(25, dtype=np.float32).reshape(5, 5)
        value = tile_server.sample_grid(data, self.meta, 2.4, 2.6)
        self.assertEqual(value, float(data[2, 3]))


class RunPinningTests(unittest.TestCase):
    def test_complete_run_wins_and_legacy_uses_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            old_run = data_dir / "GFS" / "2026010100"
            new_run = data_dir / "GFS" / "2026010112"
            old_run.mkdir(parents=True)
            new_run.mkdir(parents=True)
            (old_run / "a_f003.npy").write_bytes(b"x")
            (old_run / "b_f003.npy").write_bytes(b"x")
            (new_run / "a_f003.npy").write_bytes(b"x")

            with patch.object(tile_server, "DATA_DIR", data_dir):
                self.assertEqual(
                    tile_server.latest_run_dir("gfs").name, "2026010100"
                )
                (new_run / ".complete").write_text("{}")
                self.assertEqual(
                    tile_server.latest_run_dir("gfs").name, "2026010112"
                )


class EcmwfMetadataTests(unittest.TestCase):
    def test_total_precipitation_is_cumulative_from_init(self) -> None:
        entry = preprocess_ecmwf.make_entry(
            np.zeros((2, 2), dtype=np.float32),
            np.array([10.0, 9.0], dtype=np.float32),
            np.array([0.0, 1.0], dtype=np.float32),
            "tp",
            "Total precipitation",
            "mm",
            "20260810",
            "18",
            9,
            "2026-08-11T03:00:00",
            "ecmwf.grib2",
            "surface",
        )
        meta = entry["meta"]
        self.assertEqual(meta["accumulation_start_hour"], 0)
        self.assertEqual(meta["accumulation_end_hour"], 9)
        self.assertEqual(meta["accumulation_hours"], 9)
        self.assertEqual(meta["accumulation_type"], "accumulated since init")


if __name__ == "__main__":
    unittest.main()
