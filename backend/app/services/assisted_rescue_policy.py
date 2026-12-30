"""Explicit human-attested fallback. Never makes a GPS fix trusted."""
import math
import os

DISPATCH_REASONS = frozenset({"GPS_UNAVAILABLE", "GPS_STALE", "GPS_ACCURACY_LOW"})
ARRIVAL_REASONS = frozenset({"GPS_UNAVAILABLE", "GPS_STALE", "GPS_ACCURACY_INSUFFICIENT"})


def enabled():
    return os.getenv("AMBULANCE_ENABLE_ASSISTED_RESCUE", "false").lower() == "true"


def valid_attestation(reason, confirmed):
    return (confirmed is True and isinstance(reason, str)
            and 10 <= len(reason.strip()) <= 500)


def gps_failure_allows_assistance(reason, latest, *, arrival=False):
    """Only degraded/missing fixes; never override identity or invalid sample failures."""
    allowed = ARRIVAL_REASONS if arrival else DISPATCH_REASONS
    if reason not in allowed:
        return False
    if latest is None:
        return reason == "GPS_UNAVAILABLE"
    try:
        return (reason != "GPS_UNAVAILABLE" and not latest.is_mock
                and bool(latest.tracking_session_id) and latest.sequence_number > 0
                and math.isfinite(latest.latitude) and -90 <= latest.latitude <= 90
                and math.isfinite(latest.longitude) and -180 <= latest.longitude <= 180
                and math.isfinite(latest.accuracy_m) and latest.accuracy_m > 0
                and latest.captured_at is not None and latest.received_at is not None)
    except (TypeError, ValueError, AttributeError, OverflowError):
        return False
