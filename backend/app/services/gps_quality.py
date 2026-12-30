"""Descriptive GPS quality only; never grants dispatch or arrival authorization."""
import math


def describe_gps_quality(row, now=None):
    if row is None:
        return {"accuracy_level": "UNAVAILABLE", "freshness": "UNAVAILABLE",
                "age_seconds": None, "accuracy_m": None, "usable_for_live": False}

    result = {"accuracy_level": "UNRELIABLE", "freshness": "INVALID",
              "age_seconds": None, "accuracy_m": None, "usable_for_live": False}
    try:
        accuracy = row.accuracy_m
        if (row.is_mock or not math.isfinite(accuracy) or accuracy <= 0
                or not math.isfinite(row.latitude) or not math.isfinite(row.longitude)
                or not -90 <= row.latitude <= 90 or not -180 <= row.longitude <= 180):
            return result
        result["accuracy_m"] = accuracy
        result["accuracy_level"] = ("HIGH" if accuracy <= 30 else
                                    "MODERATE" if accuracy <= 100 else
                                    "LOW" if accuracy <= 500 else "UNRELIABLE")
        capture_age = (now - row.captured_at).total_seconds()
        receive_age = (now - row.received_at).total_seconds()
        if capture_age < -5 or receive_age < 0:
            return result
        age = max(0, capture_age, receive_age)
        result["age_seconds"] = round(age, 2)
        result["freshness"] = "FRESH" if age <= 15 else "STALE" if age <= 60 else "OFFLINE"
        result["usable_for_live"] = (result["accuracy_level"] == "HIGH"
                                     and result["freshness"] == "FRESH")
    except (AttributeError, TypeError, ValueError, OverflowError):
        return result
    return result
