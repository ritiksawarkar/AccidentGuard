"""Pure GPS classification tests; no database, network or credentials."""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from app.services.gps_quality import describe_gps_quality


class GPSQualityTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 30, 4, 0)

    def fix(self, accuracy=20, age=0, **changes):
        values = dict(accuracy_m=accuracy, latitude=21.2, longitude=79.1,
                      is_mock=False, captured_at=self.now-timedelta(seconds=age),
                      received_at=self.now-timedelta(seconds=age))
        values.update(changes)
        return describe_gps_quality(SimpleNamespace(**values), self.now)

    def test_accuracy_boundaries(self):
        for accuracy, expected in [(0.1, "HIGH"), (30, "HIGH"), (30.01, "MODERATE"),
                                   (100, "MODERATE"), (100.01, "LOW"), (500, "LOW"),
                                   (500.01, "UNRELIABLE")]:
            with self.subTest(accuracy=accuracy):
                self.assertEqual(self.fix(accuracy)["accuracy_level"], expected)

    def test_freshness_boundaries(self):
        for age, expected in [(0, "FRESH"), (15, "FRESH"), (15.01, "STALE"),
                              (60, "STALE"), (60.01, "OFFLINE")]:
            with self.subTest(age=age):
                self.assertEqual(self.fix(age=age)["freshness"], expected)

    def test_live_requires_high_and_fresh(self):
        self.assertTrue(self.fix()["usable_for_live"])
        self.assertFalse(self.fix(accuracy=100)["usable_for_live"])
        self.assertFalse(self.fix(age=16)["usable_for_live"])

    def test_invalid(self):
        for changes in [dict(is_mock=True), dict(latitude=91), dict(longitude=float("nan")),
                        dict(accuracy_m=0), dict(accuracy_m=float("inf")),
                        dict(captured_at=self.now+timedelta(seconds=6)),
                        dict(received_at=self.now+timedelta(seconds=1)), dict(captured_at=None)]:
            with self.subTest(changes=changes):
                self.assertFalse(self.fix(**changes)["usable_for_live"])

    def test_no_location(self):
        self.assertEqual(describe_gps_quality(None)["accuracy_level"], "UNAVAILABLE")
        self.assertFalse(describe_gps_quality(None)["usable_for_live"])


if __name__ == "__main__":
    unittest.main()
