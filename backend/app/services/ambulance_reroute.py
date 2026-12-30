from dataclasses import dataclass, replace
from datetime import datetime

from app.services.ambulance_progress import (
    calculate_progress,
    RouteProgress,
    finite,
    haversine,
    valid_coordinate,
)

REQUIRED_DEVIATIONS = 3

REROUTE_COOLDOWN_SECONDS = 30

MAX_GPS_AGE = 15
MAX_GPS_ACCURACY = 30

MAX_SAMPLE_GAP_SECONDS = 15
MAX_FUTURE_SECONDS = 5


@dataclass(frozen=True)
class RerouteState:

    route_id: int | None = None

    tracking_session_id: str | None = None

    last_sequence: int = 0

    last_captured_at: datetime | None = None

    consecutive_deviations: int = 0

    previous_travelled_m: float | None = None

    last_attempt_at: datetime | None = None


@dataclass(frozen=True)
class RerouteDecision:

    state: RerouteState

    should_reroute: bool

    reason: str

    progress: RouteProgress | None = None


def record_attempt(state, now):

    if (
        state.last_attempt_at is not None
        and now < state.last_attempt_at
    ):
        raise ValueError("Invalid attempt timestamp")

    return replace(
        state,
        last_attempt_at=now,
        consecutive_deviations=0,
    )


def evaluate_sample(
    route,
    latest,
    state,
    now,
):

    def result(
        reason,
        current_state=state,
        reroute=False,
        progress=None,
    ):

        return RerouteDecision(
            state=current_state,
            should_reroute=reroute,
            reason=reason,
            progress=progress,
        )

    if route is None:

        return result("NO_ACTIVE_ROUTE")

    if route.status != "ACTIVE":

        return result("ROUTE_INACTIVE")

    if (
        route.expires_at is None
        or route.expires_at <= now
    ):

        return result("ROUTE_EXPIRED")

    if latest is None:

        return result(
            "GPS_UNAVAILABLE",
            replace(
                state,
                consecutive_deviations=0,
            ),
        )

    if latest.dispatch_id != route.dispatch_id:

        return result("GPS_DISPATCH_MISMATCH")

    if (
        not latest.tracking_session_id
        or latest.sequence_number <= 0
    ):

        return result("INVALID_GPS_SESSION")

    current = state

    if (
        state.route_id != route.id
        or state.tracking_session_id
        != latest.tracking_session_id
    ):

        current = RerouteState(

            route_id=route.id,

            tracking_session_id=(
                latest.tracking_session_id
            ),

            last_attempt_at=state.last_attempt_at,
        )

    if latest.sequence_number <= current.last_sequence:

        return result(
            "DUPLICATE_OR_OLD_SAMPLE",
            current,
        )

    if (
        current.last_captured_at is not None
        and latest.captured_at
        <= current.last_captured_at
    ):

        return result(
            "OUT_OF_ORDER_SAMPLE",
            current,
        )

    gap = False

    if current.last_captured_at is not None:

        gap = (
            latest.captured_at
            - current.last_captured_at
        ).total_seconds() > MAX_SAMPLE_GAP_SECONDS

    current = replace(

        current,

        last_sequence=latest.sequence_number,

        last_captured_at=latest.captured_at,

        consecutive_deviations=(
            0 if gap
            else current.consecutive_deviations
        ),
    )

    def reset(reason):

        return result(
            reason,
            replace(
                current,
                consecutive_deviations=0,
            ),
        )

    if latest.is_mock:

        return reset("MOCK_LOCATION")

    captured_age = (
        now - latest.captured_at
    ).total_seconds()

    received_age = (
        now - latest.received_at
    ).total_seconds()

    if (
        captured_age < -MAX_FUTURE_SECONDS
        or received_age < 0
        or max(
            captured_age,
            received_age,
        ) > MAX_GPS_AGE
    ):

        return reset("GPS_STALE")

    if (
        not finite(latest.accuracy_m)
        or latest.accuracy_m <= 0
        or latest.accuracy_m > MAX_GPS_ACCURACY
    ):

        return reset("GPS_ACCURACY_LOW")

    try:

        progress = calculate_progress(

            route.geometry,

            latest.latitude,

            latest.longitude,

            latest.accuracy_m,

            route.distance_m,

            route.duration_seconds,

            previous_travelled_m=(
                current.previous_travelled_m
            ),

            bearing_deg=latest.bearing_deg,

            speed_mps=latest.speed_mps,
        )

    except ValueError:

        return reset("INVALID_ROUTE_PROGRESS")

    if not progress.off_route:

        current = replace(

            current,

            consecutive_deviations=0,

            previous_travelled_m=(

                min(
                    route.distance_m,
                    progress.travelled_m,
                )

                if progress.reliable

                else current.previous_travelled_m
            ),
        )

        return result(

            "ON_ROUTE"
            if progress.reliable
            else "POSITION_UNCERTAIN",

            current,

            progress=progress,
        )

    # Near the actual destination, a stationary ambulance may be inside a
    # building/driveway rather than on the mapped road. Do not spend ORS quota
    # on repeated jitter there. This is not arrival verification.
    radius = {"TO_VICTIM": 100.0, "TO_HOSPITAL": 150.0}.get(getattr(route, "leg", None))
    dest_lat = getattr(route, "destination_latitude", None)
    dest_lon = getattr(route, "destination_longitude", None)
    if (radius is not None and finite(latest.speed_mps) and
            0 <= latest.speed_mps <= 1.5 and
            valid_coordinate(dest_lat, dest_lon) and
            haversine(latest.latitude, latest.longitude, dest_lat, dest_lon)
                + latest.accuracy_m <= radius):
        return reset("NEAR_DESTINATION_STATIONARY")

    current = replace(

        current,

        consecutive_deviations=min(
            REQUIRED_DEVIATIONS,
            current.consecutive_deviations + 1,
        ),
    )

    if (
        current.consecutive_deviations
        < REQUIRED_DEVIATIONS
    ):

        return result(

            "DEVIATION_PENDING",

            current,

            progress=progress,
        )

    if current.last_attempt_at is not None:

        elapsed = (
            now - current.last_attempt_at
        ).total_seconds()

        if elapsed < REROUTE_COOLDOWN_SECONDS:

            return result(

                "REROUTE_COOLDOWN",

                current,

                progress=progress,
            )

    return result(

        "OFF_ROUTE_CONFIRMED",

        current,

        reroute=True,

        progress=progress,
    )
