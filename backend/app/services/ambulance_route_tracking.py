from datetime import timezone
import math

from app.models import (
    AmbulanceRoute as Route,
    AmbulanceRouteState as State,
    AmbulanceLatestLocation as Latest,
    Hospital,
)

from app.models.ambulance import utc_now

from app.services.ambulance_progress import (
    calculate_progress,
)


def utc_string(value):

    if value is None:

        return None

    return value.replace(
        tzinfo=timezone.utc
    ).isoformat()


def navigation_leg(status):

    if status in (
        "ASSIGNED",
        "EN_ROUTE_TO_VICTIM",
    ):

        return "TO_VICTIM"

    if status in (
        "PATIENT_PICKED_UP",
        "EN_ROUTE_TO_HOSPITAL",
    ):

        return "TO_HOSPITAL"

    return None


def unavailable(reason, leg=None):

    return {

        "route_available": False,

        "route_status": reason,

        "navigation_leg": leg,

        "route": None,

        "eta_seconds": None,

        "remaining_distance_m": None,

        "progress_percent": None,
    }


def route_snapshot(
    db,
    dispatch,
    location_is_live=False,
    now=None,
):

    now = now or utc_now()

    leg = navigation_leg(
        dispatch.status
    )

    if leg is None:

        return unavailable(
            "NAVIGATION_NOT_REQUIRED"
        )

    routes = db.query(Route).filter_by(
        dispatch_id=dispatch.id,
        leg=leg,
        status="ACTIVE",
    ).limit(2).all()

    if not routes:

        return unavailable(
            "ROUTE_PENDING",
            leg,
        )

    if len(routes) != 1:

        return unavailable(
            "ROUTE_CONFLICT",
            leg,
        )

    route = routes[0]

    if (
        route.expires_at is None
        or route.expires_at <= now
    ):

        return unavailable(
            "ROUTE_EXPIRED",
            leg,
        )

    if leg == "TO_VICTIM":

        destination_latitude = (
            dispatch.victim_latitude
        )

        destination_longitude = (
            dispatch.victim_longitude
        )

    else:

        hospital = db.get(
            Hospital,
            dispatch.receiving_hospital_id,
        )

        if hospital is None or not hospital.is_active:

            return unavailable(
                "DESTINATION_UNAVAILABLE",
                leg,
            )

        destination_latitude = hospital.latitude

        destination_longitude = hospital.longitude

    if (
        route.destination_latitude
        != destination_latitude
        or route.destination_longitude
        != destination_longitude
    ):

        return unavailable(
            "DESTINATION_CHANGED",
            leg,
        )

    result = {

        "route_available": True,

        "route_status": "AVAILABLE",

        "navigation_leg": leg,

        "eta_seconds": None,

        "remaining_distance_m": None,

        "progress_percent": None,

        "route": {

            "id": route.id,

            "version": route.version,

            "leg": route.leg,

            "provider": route.provider,

            "profile": route.profile,

            "geometry": {

                "type": "LineString",

                "coordinates": route.geometry,
            },

            "distance_m": route.distance_m,

            "duration_seconds": (
                route.duration_seconds
            ),

            "destination": {

                "latitude": (
                    route.destination_latitude
                ),

                "longitude": (
                    route.destination_longitude
                ),
            },

            "created_at": utc_string(
                route.created_at
            ),

            "expires_at": utc_string(
                route.expires_at
            ),

            "eta_type": "ESTIMATED",

            "live_traffic": False,

            "navigation_steps": (
                route.navigation_steps
            ),
        },
    }

    if not location_is_live:

        result["route_status"] = "GPS_NOT_LIVE"

        return result

    latest = db.get(
        Latest,
        dispatch.ambulance_id,
    )

    if (
        latest is None
        or latest.dispatch_id != dispatch.id
        or latest.driver_user_id != dispatch.driver_user_id
        or latest.is_mock
    ):

        result["route_status"] = "GPS_UNAVAILABLE"

        return result

    if (
        latest.tracking_session_id
        != route.origin_tracking_session_id
    ):

        result["route_status"] = "GPS_SESSION_CHANGED"

        return result

    age = max(

        (now - latest.captured_at).total_seconds(),

        (now - latest.received_at).total_seconds(),
    )

    if (
        age > 15
        or latest.captured_at > now
        or latest.received_at > now
    ):

        result["route_status"] = "GPS_STALE"

        return result

    state = db.get(
        State,
        (dispatch.id, leg),
    )

    previous_progress = None

    if (
        state is not None
        and state.route_id == route.id
        and state.tracking_session_id
        == latest.tracking_session_id
        and state.last_sequence
        <= latest.sequence_number
    ):

        previous_progress = (
            state.previous_travelled_m
        )

    try:

        progress = calculate_progress(

            route.geometry,

            latest.latitude,

            latest.longitude,

            latest.accuracy_m,

            route.distance_m,

            route.duration_seconds,

            previous_travelled_m=previous_progress,

            bearing_deg=latest.bearing_deg,

            speed_mps=latest.speed_mps,
        )

    except ValueError:

        result["route_status"] = "POSITION_UNCERTAIN"

        return result

    if progress.off_route:

        result["route_status"] = "OFF_ROUTE"

        return result

    if not progress.reliable:

        result["route_status"] = "POSITION_UNCERTAIN"

        return result

    result["eta_seconds"] = (
        progress.remaining_eta_seconds
    )

    result["remaining_distance_m"] = (
        progress.remaining_m
    )

    result["progress_percent"] = (
        progress.progress_percent
    )

    return result
