from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import math
from app.services.navigation_guidance import valid_steps

from app.services.road_routing import (
    Point,
    Unavailable,
    validated_plan,
)

from app.models.ambulance import utc_now


VALID_LEGS = {
    "TO_VICTIM",
    "TO_HOSPITAL",
}

MAX_GPS_AGE = 15
MAX_GPS_ACCURACY = 30
MAX_FUTURE_SECONDS = 5

# Conservative application-level retention.
# Provider terms must be confirmed before production use.
MAX_ROUTE_RETENTION = 3600


@dataclass(frozen=True)
class RouteRequest:

    dispatch_id: int

    leg: str

    origin: Point

    destination: Point

    gps_sequence: int

    tracking_session_id: str

    dispatch_revision: int

    receiving_hospital_id: int


def build_route_request(
    dispatch,
    latest,
    receiving_hospital=None,
    now=None,
):

    now = now or utc_now()

    if dispatch is None or latest is None:
        raise Unavailable("missing_location")

    if dispatch.status in (
        "ASSIGNED",
        "EN_ROUTE_TO_VICTIM",
    ):

        leg = "TO_VICTIM"

        destination_latitude = (
            dispatch.victim_latitude
        )

        destination_longitude = (
            dispatch.victim_longitude
        )

    elif dispatch.status in (
        "PATIENT_PICKED_UP",
        "EN_ROUTE_TO_HOSPITAL",
    ):

        leg = "TO_HOSPITAL"

        if (
            receiving_hospital is None
            or receiving_hospital.id
            != dispatch.receiving_hospital_id
            or not receiving_hospital.is_active
        ):
            raise Unavailable("hospital_unavailable")

        destination_latitude = (
            receiving_hospital.latitude
        )

        destination_longitude = (
            receiving_hospital.longitude
        )

    else:

        raise Unavailable("navigation_not_required")

    if (
        latest.ambulance_id != dispatch.ambulance_id
        or latest.driver_user_id != dispatch.driver_user_id
        or latest.dispatch_id != dispatch.id
    ):

        raise Unavailable("gps_identity_mismatch")

    if latest.is_mock:

        raise Unavailable("mock_location")

    captured_age = (
        now - latest.captured_at
    ).total_seconds()

    received_age = (
        now - latest.received_at
    ).total_seconds()

    if (
        captured_age < -MAX_FUTURE_SECONDS
        or received_age < 0
        or max(captured_age, received_age) > MAX_GPS_AGE
    ):

        raise Unavailable("gps_stale")

    if (
        not math.isfinite(latest.accuracy_m)
        or latest.accuracy_m <= 0
        or latest.accuracy_m > MAX_GPS_ACCURACY
    ):

        raise Unavailable("gps_accuracy_low")

    if (
        not latest.tracking_session_id
        or latest.sequence_number <= 0
    ):

        raise Unavailable("gps_session_unavailable")

    if (
        destination_latitude is None
        or destination_longitude is None
    ):

        raise Unavailable("destination_unavailable")

    return RouteRequest(

        dispatch_id=dispatch.id,

        leg=leg,

        origin=Point(
            latest.latitude,
            latest.longitude,
        ),

        destination=Point(
            destination_latitude,
            destination_longitude,
        ),

        gps_sequence=latest.sequence_number,

        tracking_session_id=latest.tracking_session_id,

        dispatch_revision=dispatch.revision,

        receiving_hospital_id=dispatch.receiving_hospital_id,
    )


async def calculate_route(
    request: RouteRequest,
    provider=None,
    refresh=False,
):

    if request.leg not in VALID_LEGS and request.leg != "TO_TRANSFER":

        raise Unavailable("invalid_route_leg")

    if provider is None:

        # Reuse the application's shared provider instance.
        from app.routers.routing import roads

        provider = roads

    if provider.provider != "ors":

        raise Unavailable("ors_not_configured")

    raw = await provider.plan(
        request.origin,
        request.destination,
        refresh=refresh,
    )

    try:

        plan = validated_plan(
            raw["geometry"],
            raw["distance_m"],
            raw["duration_s"],
            request.origin,
            request.destination,
        )

        calculated_at = datetime.fromisoformat(
            raw["calculated_at"].replace(
                "Z", "+00:00"
            )
        )

        if calculated_at.tzinfo is None:

            raise ValueError(
                "Missing provider timestamp"
            )

        calculated_at = calculated_at.astimezone(
            timezone.utc
        ).replace(tzinfo=None)

    except (
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
    ):

        raise Unavailable(
            "invalid_response"
        ) from None

    now = utc_now()

    if calculated_at > now + timedelta(
        seconds=MAX_FUTURE_SECONDS
    ):

        raise Unavailable("invalid_response")

    retention = min(
        MAX_ROUTE_RETENTION,
        int(provider.retention),
    )

    if retention <= 0:

        raise Unavailable("invalid_configuration")

    expires_at = calculated_at + timedelta(
        seconds=retention
    )

    if expires_at <= now:

        raise Unavailable("route_expired")

    return {

        "dispatch_id": request.dispatch_id,

        "leg": request.leg,

        "provider": "ORS",

        "profile": provider.profile,

        "origin_latitude": request.origin.latitude,

        "origin_longitude": request.origin.longitude,

        "destination_latitude": (
            request.destination.latitude
        ),

        "destination_longitude": (
            request.destination.longitude
        ),

        "distance_m": plan["distance_m"],

        "duration_seconds": plan["duration_s"],

        "geometry": plan["geometry"]["coordinates"],

        "navigation_steps": valid_steps(
            [{"steps": raw.get("navigation_steps")}],
            len(plan["geometry"]["coordinates"]),
        ),

        "origin_gps_sequence": str(
            request.gps_sequence
        ),

        "origin_tracking_session_id": (
            request.tracking_session_id
        ),

        "created_at": calculated_at,

        "expires_at": expires_at,

        "provider_metadata": {
            "distance_unit": "metres",
            "duration_unit": "seconds",
            "eta_type": "ESTIMATED",
            "live_traffic": False,
        },
    }
