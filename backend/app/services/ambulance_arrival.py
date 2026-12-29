from dataclasses import dataclass
from datetime import datetime, timezone
import math


MAX_GPS_AGE_SECONDS = 15

MAX_FUTURE_SECONDS = 5

MAX_ACCURACY_M = 30

VICTIM_RADIUS_M = 100

HOSPITAL_RADIUS_M = 150

EARTH_RADIUS_M = 6371000


@dataclass(frozen=True)
class ArrivalResult:

    verified: bool

    reason: str

    distance_m: float | None = None

    accuracy_m: float | None = None

    allowed_radius_m: float | None = None

    gps_age_seconds: float | None = None


def utc_now():

    return datetime.now(
        timezone.utc
    ).replace(tzinfo=None)


def valid_coordinate(latitude, longitude):

    try:

        return (
            math.isfinite(latitude)
            and math.isfinite(longitude)
            and -90 <= latitude <= 90
            and -180 <= longitude <= 180
        )

    except (TypeError, ValueError):

        return False


def distance_between(
    latitude1,
    longitude1,
    latitude2,
    longitude2,
):

    if not valid_coordinate(
        latitude1, longitude1
    ) or not valid_coordinate(
        latitude2, longitude2
    ):

        raise ValueError("Invalid coordinates")

    lat1 = math.radians(latitude1)

    lat2 = math.radians(latitude2)

    delta_lat = lat2 - lat1

    delta_lon = math.radians(
        longitude2 - longitude1
    )

    a = (

        math.sin(delta_lat / 2) ** 2

        + math.cos(lat1)

        * math.cos(lat2)

        * math.sin(delta_lon / 2) ** 2
    )

    a = min(1, max(0, a))

    return (
        2
        * EARTH_RADIUS_M
        * math.asin(math.sqrt(a))
    )


def verify_arrival(
    dispatch,
    latest,
    assignment,
    membership,
    action,
    receiving_hospital=None,
    now=None,
):

    now = now or utc_now()

    if action == "ARRIVE_AT_VICTIM":

        if dispatch.status != "EN_ROUTE_TO_VICTIM":

            return ArrivalResult(
                False, "INVALID_ARRIVAL_PHASE"
            )

        latitude = dispatch.victim_latitude

        longitude = dispatch.victim_longitude

        radius = VICTIM_RADIUS_M

    elif action == "ARRIVE_AT_HOSPITAL":

        if dispatch.status != "EN_ROUTE_TO_HOSPITAL":

            return ArrivalResult(
                False, "INVALID_ARRIVAL_PHASE"
            )

        if (
            receiving_hospital is None
            or not receiving_hospital.is_active
            or receiving_hospital.id
            != dispatch.receiving_hospital_id
        ):

            return ArrivalResult(
                False,
                "DESTINATION_UNAVAILABLE",
            )

        latitude = receiving_hospital.latitude

        longitude = receiving_hospital.longitude

        radius = HOSPITAL_RADIUS_M

    else:

        return ArrivalResult(
            False,
            "INVALID_ARRIVAL_ACTION",
        )

    if not valid_coordinate(
        latitude,
        longitude,
    ):

        return ArrivalResult(
            False,
            "DESTINATION_UNAVAILABLE",
        )

    if latest is None:

        return ArrivalResult(
            False,
            "GPS_UNAVAILABLE",
        )

    if (
        latest.dispatch_id != dispatch.id
        or latest.ambulance_id != dispatch.ambulance_id
        or latest.driver_user_id != dispatch.driver_user_id
    ):

        return ArrivalResult(
            False,
            "GPS_IDENTITY_MISMATCH",
        )

    if (
        assignment is None
        or membership is None
        or assignment.ambulance_id != dispatch.ambulance_id
        or assignment.driver_user_id != dispatch.driver_user_id
        or assignment.hospital_id != dispatch.hospital_id
        or membership.user_id != dispatch.driver_user_id
        or membership.hospital_id != dispatch.hospital_id
        or membership.status != "ACCEPTED"
        or membership.duty_status != "ON_DUTY"
    ):

        return ArrivalResult(
            False,
            "DRIVER_NOT_AUTHORIZED",
        )

    if latest.is_mock:

        return ArrivalResult(
            False,
            "MOCK_LOCATION",
        )

    if (
        latest.assignment_started_at
        != assignment.assigned_at
    ):

        return ArrivalResult(
            False,
            "GPS_ASSIGNMENT_CHANGED",
        )

    if (
        latest.captured_at is None
        or latest.received_at is None
    ):

        return ArrivalResult(
            False,
            "GPS_TIMESTAMP_UNAVAILABLE",
        )

    generation = max(

        assignment.assigned_at,

        membership.updated_at,
        dispatch.assigned_at,

    ).replace(microsecond=0)

    if (
        latest.captured_at < generation
        or latest.received_at < generation

    ):

        return ArrivalResult(
            False,
            "GPS_GENERATION_CHANGED",
        )

    capture_age = (
        now - latest.captured_at
    ).total_seconds()

    receive_age = (
        now - latest.received_at
    ).total_seconds()

    if (
        capture_age < -MAX_FUTURE_SECONDS
        or receive_age < 0
    ):

        return ArrivalResult(
            False,
            "GPS_FUTURE_TIMESTAMP",
        )

    age = max(
        capture_age,
        receive_age,
        0,
    )

    if age > MAX_GPS_AGE_SECONDS:

        return ArrivalResult(
            False,
            "GPS_STALE",
            gps_age_seconds=age,
        )

    accuracy = latest.accuracy_m

    if (
        accuracy is None
        or not math.isfinite(accuracy)
        or not 0 < accuracy <= MAX_ACCURACY_M
    ):

        return ArrivalResult(
            False,
            "GPS_ACCURACY_INSUFFICIENT",
        )

    if not valid_coordinate(
        latest.latitude,
        latest.longitude,
    ):

        return ArrivalResult(
            False,
            "GPS_COORDINATES_INVALID",
        )

    distance = distance_between(

        latest.latitude,

        latest.longitude,

        latitude,

        longitude,
    )

    # Conservative proximity check:
    # Include the reported GPS uncertainty.

    verified = (
        distance + accuracy <= radius
    )

    return ArrivalResult(

        verified=verified,

        reason=(
            "ARRIVAL_VERIFIED"
            if verified
            else "OUTSIDE_ARRIVAL_RADIUS"
        ),

        distance_m=round(distance, 2),

        accuracy_m=accuracy,

        allowed_radius_m=radius,

        gps_age_seconds=round(age, 2),
    )
