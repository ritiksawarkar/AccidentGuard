import os
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from app.services.reliable_gps import remember, historical_position


class MemoryDB:
    def __init__(self):
        self.saved = None
    def get(self, *args, **kwargs):
        return self.saved
    def add(self, row):
        self.saved = row
    def delete(self, row):
        self.saved = None
    def flush(self):
        pass


class ReliableGPSTest(unittest.TestCase):
    def setUp(self):
        self.db = MemoryDB()
        self.now = datetime(2026, 12, 30, 4, 0)
        self.row = SimpleNamespace(ambulance_id=1, driver_user_id=2, dispatch_id=3,
            tracking_session_id="test-session", assignment_started_at=self.now,
            sequence_number=1, latitude=21.2, longitude=79.1, accuracy_m=20,
            captured_at=self.now, received_at=self.now, is_mock=False)
        self.flag = patch.dict(os.environ, {"AMBULANCE_ENABLE_RELIABLE_GPS": "true"})
        self.flag.start()
        self.addCleanup(self.flag.stop)

    def test_preserves_then_recovers(self):
        remember(self.db, self.row, self.now)
        self.row.sequence_number = 2
        self.row.accuracy_m = 180
        remember(self.db, self.row, self.now)
        result = historical_position(self.db, self.row, self.now)
        self.assertEqual(result["sequence_number"], 1)
        self.assertFalse(result["is_live"])
        self.row.sequence_number = 3
        self.row.accuracy_m = 12
        remember(self.db, self.row, self.now)
        self.assertEqual(self.db.saved.sequence_number, 3)

    def test_scope_change(self):
        remember(self.db, self.row, self.now)
        self.row.dispatch_id = None
        self.row.accuracy_m = 100
        self.assertIsNone(historical_position(self.db, self.row, self.now))
        remember(self.db, self.row, self.now)
        self.assertIsNone(self.db.saved)

    def test_session_change(self):
        remember(self.db, self.row, self.now)
        self.row.tracking_session_id = "new-session"
        self.assertIsNone(historical_position(self.db, self.row, self.now))

    def test_expiry(self):
        remember(self.db, self.row, self.now)
        self.assertIsNone(historical_position(self.db, self.row, self.now + timedelta(seconds=301)))

    def test_mock(self):
        self.row.is_mock = True
        remember(self.db, self.row, self.now)
        self.assertIsNone(self.db.saved)

    def test_disabled(self):
        with patch.dict(os.environ, {"AMBULANCE_ENABLE_RELIABLE_GPS": "false"}):
            remember(self.db, self.row, self.now)
            self.assertIsNone(self.db.saved)


if __name__ == "__main__":
    unittest.main()
