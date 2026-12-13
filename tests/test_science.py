"""Regression tests for scientific correctness and run consistency."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import download_chirps  # noqa: E402
import download_gfs  # noqa: E402
import ingest  # noqa: E402
import tile_server  # noqa: E402
from data_handlers import case_study, preprocess_ecmwf  # noqa: E402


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


class StagingCompletenessTests(unittest.TestCase):
    def _write_required(self, staging: Path, model: str, steps: list[int]) -> None:
        for step in steps:
            for field in ingest.REQUIRED_FIELDS[model]:
                npy = staging / f"{field}_2026010100_f{step:03d}.npy"
                npy.write_bytes(b"x")
                npy.with_suffix(".json").write_text("{}")

    def test_complete_gfs_staging_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp)
            self._write_required(staging, "gfs", [3, 24])
            ingest.validate_staging("gfs", staging, [3, 24])

    def test_missing_precipitation_blocks_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp)
            self._write_required(staging, "gfs", [3, 24])
            (staging / "APCP_surface_2026010100_f024.npy").unlink()
            with self.assertRaises(RuntimeError):
                ingest.validate_staging("gfs", staging, [3, 24])

    def test_missing_ecmwf_tp_blocks_publication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp)
            self._write_required(staging, "ecmwf", [24])
            (staging / "tp_surface_2026010100_f024.npy").unlink()
            with self.assertRaises(RuntimeError):
                ingest.validate_staging("ecmwf", staging, [24])


class ComparisonApiTests(unittest.TestCase):
    def _write_run(
        self,
        data_dir: Path,
        model: str,
        run_tag: str,
        step: int,
        fields: dict[str, float],
    ) -> None:
        model_dir = data_dir / ("GFS" if model == "gfs" else "ecmwf-hres")
        run_dir = model_dir / run_tag
        run_dir.mkdir(parents=True, exist_ok=True)
        meta = {
            "run": run_tag,
            "date": run_tag[:8],
            "cycle": run_tag[8:],
            "valid_time": f"{run_tag[:4]}-{run_tag[4:6]}-{run_tag[6:8]}T{step:02d}:00:00",
            "lat_min": 6.0,
            "lat_max": 12.0,
            "lon_min": 5.0,
            "lon_max": 9.0,
        }
        for name, value in fields.items():
            npy = run_dir / f"{name}_f{step:03d}.npy"
            np.save(npy, np.full((3, 3), value, dtype=np.float32))
            entry_meta = dict(meta)
            if name in {"APCP_surface", "tp_surface"}:
                entry_meta.update(
                    {
                        "accumulation_start_hour": 0,
                        "accumulation_end_hour": step,
                        "accumulation_hours": step,
                        "accumulation_type": "accumulated since init",
                    }
                )
            npy.with_suffix(".json").write_text(json.dumps(entry_meta))
        (run_dir / ".complete").write_text("{}")

    def test_compare_aligns_lead_hours_and_differences(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            self._write_run(
                data_dir,
                "gfs",
                "2026010100",
                24,
                {"APCP_surface": 10.0, "TMP_2m": 30.0, "WIND_10m_speed": 5.0},
            )
            self._write_run(
                data_dir,
                "ecmwf",
                "2026010100",
                3,
                {"tp_surface": 1.0, "t2m": 27.0, "WIND_10m_speed": 4.0},
            )
            self._write_run(
                data_dir,
                "ecmwf",
                "2026010100",
                24,
                {"tp_surface": 8.0, "t2m": 28.0, "WIND_10m_speed": 7.0},
            )

            with patch.object(tile_server, "DATA_DIR", data_dir):
                result = tile_server.api_compare(lat=9.0, lon=7.0)

        self.assertEqual(result["steps"], [3, 24])
        self.assertEqual(result["missing_models"], [])
        self.assertEqual(result["series"][0]["gfs"]["precip"], None)
        self.assertAlmostEqual(result["series"][1]["gfs"]["precip"], 10.0)
        self.assertAlmostEqual(
            result["series"][1]["difference"]["precip"], 2.0
        )
        self.assertAlmostEqual(
            result["series"][1]["difference"]["temp_2m"], 2.0
        )
        self.assertAlmostEqual(
            result["series"][1]["difference"]["wind_10m"], -2.0
        )
        self.assertEqual(
            result["series"][1]["gfs"]["precip_accumulation"]["hours"], 24
        )

    def test_compare_reports_missing_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            self._write_run(
                data_dir,
                "gfs",
                "2026010100",
                24,
                {"APCP_surface": 10.0, "TMP_2m": 30.0, "WIND_10m_speed": 5.0},
            )
            with patch.object(tile_server, "DATA_DIR", data_dir):
                result = tile_server.api_compare(lat=9.0, lon=7.0)
        self.assertEqual(result["missing_models"], ["ecmwf"])
        self.assertIsNone(result["models"]["ecmwf"]["run"])
        self.assertIsNone(result["series"][0]["ecmwf"]["precip"])


class CaseStudyMathTests(unittest.TestCase):
    def test_accumulation_difference_masks_invalid_cells(self) -> None:
        newer = np.array([[5.0, -9999.0], [8.0, 10.0]], dtype=np.float32)
        older = np.array([[1.0, 2.0], [3.0, -9999.0]], dtype=np.float32)
        result = case_study.subtract_accumulations(newer, older)
        self.assertEqual(result[0, 0], 4.0)
        self.assertTrue(np.isnan(result[0, 1]))
        self.assertEqual(result[1, 0], 5.0)
        self.assertTrue(np.isnan(result[1, 1]))

    def test_continuous_scores_match_known_values(self) -> None:
        forecast = np.array([2.0, 4.0])
        observed = np.array([1.0, 2.0])
        result = case_study.continuous_scores(forecast, observed)
        self.assertEqual(result["n"], 2)
        self.assertAlmostEqual(result["mae"], 1.5)
        self.assertAlmostEqual(result["rmse"], np.sqrt(2.5))
        self.assertAlmostEqual(result["bias"], 1.5)
        self.assertAlmostEqual(result["correlation"], 1.0)

    def test_contingency_scores_match_known_counts(self) -> None:
        forecast = np.array([0.0, 10.0, 30.0, 60.0])
        observed = np.array([2.0, 0.0, 25.0, 55.0])
        result = case_study.contingency_scores(forecast, observed, (10.0,))
        values = result["10"]
        self.assertEqual(values["hits"], 2)
        self.assertEqual(values["misses"], 0)
        self.assertEqual(values["false_alarms"], 1)
        self.assertEqual(values["correct_negatives"], 1)
        self.assertAlmostEqual(values["pod"], 1.0)
        self.assertAlmostEqual(values["far"], 1 / 3)
        self.assertAlmostEqual(values["csi"], 2 / 3)

    def test_chirps_url_and_missing_handling(self) -> None:
        self.assertEqual(
            download_chirps.chirps_url("20250909"),
            (
                "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/daily/final/rnl/"
                "2025/chirps-v3.0.rnl.2025.09.09.tif"
            ),
        )
        result = case_study.subtract_accumulations(
            np.array([-9999.0]), np.array([1.0])
        )
        self.assertTrue(np.isnan(result[0]))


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
