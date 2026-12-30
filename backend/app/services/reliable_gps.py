"""Historical position only. Never authorizes dispatch, arrival or live ETA."""
import os
from app.models.ambulance_reliable_location import AmbulanceReliableLocation
from app.services.gps_quality import describe_gps_quality


def enabled():
    return os.getenv("AMBULANCE_ENABLE_RELIABLE_GPS", "false").lower() == "true"


SCOPE = ("driver_user_id", "dispatch_id", "tracking_session_id", "assignment_started_at")
FIELDS = SCOPE + ("sequence_number", "latitude", "longitude", "accuracy_m", "captured_at", "received_at")


def same_scope(saved, latest):
    return all(getattr(saved, k) == getattr(latest, k) for k in SCOPE)


def remember(db, latest, now):
    # Caller holds the existing ambulance/assignment lock in the GPS transaction.
    if not enabled():
        return
    saved = db.get(AmbulanceReliableLocation, latest.ambulance_id, with_for_update=True)
    if saved is not None and not same_scope(saved, latest):
        db.delete(saved)
        db.flush()
        saved = None
    if not describe_gps_quality(latest, now)["usable_for_live"]:
        return
    if saved is not None and latest.sequence_number <= saved.sequence_number:
        return
    values = {k: getattr(latest, k) for k in FIELDS}
    if saved is None:
        db.add(AmbulanceReliableLocation(ambulance_id=latest.ambulance_id, **values))
    else:
        for k, v in values.items():
            setattr(saved, k, v)


def historical_position(db, latest, now):
    if not enabled():
        return None
    saved = db.get(AmbulanceReliableLocation, latest.ambulance_id)
    if saved is None or not same_scope(saved, latest):
        return None
    age = max((now - saved.captured_at).total_seconds(), (now - saved.received_at).total_seconds(), 0)
    # Retain one historical point; do not expose old positions indefinitely.
    if age > 300 or saved.received_at > now or saved.sequence_number > latest.sequence_number:
        return None
    return {"latitude": saved.latitude, "longitude": saved.longitude,
            "accuracy_m": saved.accuracy_m, "age_seconds": round(age, 2),
            "captured_at": saved.captured_at.isoformat() + "Z",
            "sequence_number": saved.sequence_number,
            "source": "LAST_RELIABLE_GPS", "is_live": False}
