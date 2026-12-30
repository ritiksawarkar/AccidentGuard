import unittest
from types import SimpleNamespace
from unittest.mock import patch
from app.services.assisted_rescue_policy import enabled, valid_attestation, gps_failure_allows_assistance


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.fix = SimpleNamespace(is_mock=False, tracking_session_id="session", sequence_number=1,
            latitude=21.2, longitude=79.1, accuracy_m=200, captured_at=1, received_at=1)

    def test_disabled_by_default(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(enabled())
        with patch.dict("os.environ", {"AMBULANCE_ENABLE_ASSISTED_RESCUE": "true"}):
            self.assertTrue(enabled())

    def test_attestation(self):
        self.assertTrue(valid_attestation("Driver confirmed location", True))
        for reason, confirmed in [("   short  ", True), ("Driver confirmed location", False), ("Driver confirmed location", 1)]:
            self.assertFalse(valid_attestation(reason, confirmed))

    def test_missing(self):
        self.assertTrue(gps_failure_allows_assistance("GPS_UNAVAILABLE", None))
        self.assertFalse(gps_failure_allows_assistance("GPS_STALE", None))

    def test_degraded(self):
        self.assertTrue(gps_failure_allows_assistance("GPS_ACCURACY_LOW", self.fix))
        self.assertTrue(gps_failure_allows_assistance("GPS_STALE", self.fix, arrival=True))
        self.assertTrue(gps_failure_allows_assistance("GPS_ACCURACY_INSUFFICIENT", self.fix, arrival=True))

    def test_identity_and_distance_not_overridden(self):
        for reason in ("MOCK_LOCATION", "GPS_DRIVER_MISMATCH", "GPS_ASSIGNMENT_MISMATCH", "GPS_IDENTITY_MISMATCH", "OUTSIDE_ARRIVAL_RADIUS", "RESOURCE_BUSY"):
            self.assertFalse(gps_failure_allows_assistance(reason, self.fix, arrival=True))
            self.assertFalse(gps_failure_allows_assistance(reason, self.fix))

    def test_invalid_fix(self):
        for field, val in [("is_mock", True), ("accuracy_m", float("nan")), ("latitude", 99), ("tracking_session_id", ""), ("sequence_number", 0)]:
            fix = SimpleNamespace(**vars(self.fix)); setattr(fix, field, val)
            self.assertFalse(gps_failure_allows_assistance("GPS_STALE", fix))


if __name__ == "__main__":
    unittest.main()
