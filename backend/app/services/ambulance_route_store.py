from datetime import timedelta

from app.models import AmbulanceRouteState

from app.services.ambulance_route_coordination import (
    verify_locked_lease,
)


from app.models import (
    Accident,
    Hospital,
    User,
    Ambulance,
    AmbulanceDispatch as Dispatch,
    AmbulanceActiveReservation as Reservation,
    AmbulanceLatestLocation as Latest,
    AmbulanceDriverAssignment as Assignment,
    HospitalDriverMembership as Membership,
    AmbulanceRoute as Route,
)

from app.models.ambulance import utc_now

from app.routers.ambulance_drivers import hospital_approved

from app.services.ambulance_routing import (
    build_route_request,
    MAX_ROUTE_RETENTION,
)

from app.services.road_routing import (
    Unavailable,
    validated_plan,
)

MAX_ORIGIN_MOVEMENT_M = 100

VALID_REASONS = {
    "INITIAL_ROUTE",
    "OFF_ROUTE",
    "ROUTE_EXPIRED",
    "DESTINATION_CHANGED",
    "SESSION_CHANGED",
}


def locked(db, model, identity):

    return db.get(
        model,
        identity,
        populate_existing=True,
        with_for_update=True,
    )


def persist_route(
    db,
    request,
    values,
    expected_route_id,
    reason,
    now=None,
    *,
    lease_token=None,
):

    if not lease_token:

        raise Unavailable("route_lease_required")

    if reason not in VALID_REASONS:

        raise Unavailable("invalid_reroute_reason")

    # A dedicated short transaction.
    # Never perform an ORS network request inside it.

    with db.begin():

        initial = db.get(
            Dispatch,
            request.dispatch_id,
        )

        if initial is None:

            raise Unavailable("dispatch_unavailable")

        accident_id = initial.accident_id
        hospital_id = initial.hospital_id

        locked(db, Accident, accident_id)

        hospital = locked(
            db, Hospital, hospital_id
        )

        if (
            hospital is None
            or not hospital.is_active
            or not hospital_approved(hospital.id)
        ):

            raise Unavailable("hospital_unavailable")

        dispatch = locked(
            db, Dispatch, request.dispatch_id
        )

        if (
            dispatch is None
            or dispatch.hospital_id != hospital_id
            or dispatch.accident_id != accident_id
            or dispatch.revision != request.dispatch_revision
            or dispatch.receiving_hospital_id
            != request.receiving_hospital_id
        ):

            raise Unavailable("dispatch_changed")

        reservation = locked(
            db, Reservation, dispatch.id
        )

        if (
            reservation is None
            or reservation.accident_id != dispatch.accident_id
            or reservation.ambulance_id != dispatch.ambulance_id
            or reservation.driver_user_id != dispatch.driver_user_id
        ):

            raise Unavailable("reservation_unavailable")

        ambulance = locked(
            db, Ambulance, dispatch.ambulance_id
        )

        driver = locked(
            db, User, dispatch.driver_user_id
        )

        if (
            ambulance is None
            or not ambulance.is_active
            or ambulance.fleet_status != "OPERATIONAL"
            or ambulance.hospital_id != hospital_id
            or driver is None
            or not driver.is_active
        ):

            raise Unavailable("driver_unavailable")

        assignment = locked(
            db, Assignment, dispatch.ambulance_id
        )

        membership = db.query(
            Membership
        ).filter_by(
            hospital_id=hospital_id,
            user_id=dispatch.driver_user_id,
        ).populate_existing().with_for_update().first()

        if (
            assignment is None
            or assignment.hospital_id != hospital_id
            or assignment.driver_user_id != dispatch.driver_user_id
            or membership is None
            or membership.status != "ACCEPTED"
            or membership.duty_status != "ON_DUTY"
        ):

            raise Unavailable("assignment_changed")

        latest = locked(
            db, Latest, dispatch.ambulance_id
        )

        if latest is None:

            raise Unavailable("missing_location")

        generation = max(
            assignment.assigned_at,
            membership.updated_at,
            dispatch.assigned_at,
        ).replace(microsecond=0)

        if (
            latest.assignment_started_at != assignment.assigned_at
            or latest.captured_at < generation
            or latest.received_at < generation
        ):

            raise Unavailable("gps_assignment_changed")

        receiving = locked(
            db,
            Hospital,
            dispatch.receiving_hospital_id,
        )

        timestamp = now or utc_now()

        if not verify_locked_lease(
            db,
            dispatch.id,
            request.leg,
            lease_token,
            timestamp,
        ):

            raise Unavailable("route_lease_invalid")

        coordination = db.get(
            AmbulanceRouteState,
            (dispatch.id, request.leg),
        )

        current_request = build_route_request(
            dispatch,
            latest,
            receiving,
            timestamp,
        )

        if current_request.leg != request.leg:

            raise Unavailable("route_leg_changed")

        if current_request.destination != request.destination:

            raise Unavailable("destination_changed")

        if (
            current_request.tracking_session_id
            != request.tracking_session_id
            or current_request.gps_sequence
            < request.gps_sequence
        ):

            raise Unavailable("gps_session_changed")

        if (
            current_request.origin.separation(
                request.origin
            ) > MAX_ORIGIN_MOVEMENT_M
        ):

            raise Unavailable("route_origin_changed")

        active = db.query(Route).filter_by(
            dispatch_id=dispatch.id,
            leg=request.leg,
            status="ACTIVE",
        ).with_for_update().all()

        if len(active) > 1:

            raise Unavailable("multiple_active_routes")

        previous_active = (
            active[0] if active else None
        )

        current_id = (
            previous_active.id
            if previous_active else None
        )

        # Compare-and-swap protection.
        # Another worker may have saved a newer route.

        if current_id != expected_route_id:

            raise Unavailable("route_version_changed")

        if (
            values["dispatch_id"] != request.dispatch_id
            or values["leg"] != request.leg
            or values["provider"] != "ORS"
            or values["origin_tracking_session_id"]
            != request.tracking_session_id
            or values["origin_gps_sequence"]
            != str(request.gps_sequence)
        ):

            raise Unavailable("route_identity_mismatch")

        if (
            values["origin_latitude"] != request.origin.latitude
            or values["origin_longitude"] != request.origin.longitude
            or values["destination_latitude"] != request.destination.latitude
            or values["destination_longitude"] != request.destination.longitude
        ):

            raise Unavailable("route_coordinates_changed")

        if (
            values["expires_at"] <= timestamp
            or values["created_at"] > timestamp + timedelta(seconds=5)
            or values["expires_at"] <= values["created_at"]
            or values["expires_at"] >
            values["created_at"] + timedelta(seconds=MAX_ROUTE_RETENTION)
        ):

            raise Unavailable("route_expired")

        validated_plan(
            {
                "type": "LineString",
                "coordinates": values["geometry"],
            },
            values["distance_m"],
            values["duration_seconds"],
            request.origin,
            request.destination,
        )

        last_version = db.query(Route).filter_by(
            dispatch_id=dispatch.id,
            leg=request.leg,
        ).order_by(
            Route.version.desc()
        ).with_for_update().first()

        next_version = (
            last_version.version + 1
            if last_version else 1
        )

        if previous_active is not None:

            previous_active.status = "SUPERSEDED"
            previous_active.superseded_at = timestamp

        replacement = Route(

            **values,

            version=next_version,

            status="ACTIVE",

            reroute_reason=reason,

            previous_route_id=(
                last_version.id
                if last_version else None
            ),
        )

        db.add(replacement)

        db.flush()

        # Recheck expiry immediately before completing
        # the transaction. The state row remains locked.

        finished_at = now or utc_now()

        if (
            coordination.lease_token != lease_token
            or coordination.lease_expires_at is None
            or coordination.lease_expires_at <= finished_at
        ):

            raise Unavailable("route_lease_invalid")

        coordination.route_id = replacement.id

        coordination.tracking_session_id = (
            request.tracking_session_id
        )

        coordination.last_sequence = (
            request.gps_sequence
        )

        coordination.last_captured_at = None

        coordination.consecutive_deviations = 0

        coordination.previous_travelled_m = None

        coordination.lease_token = None

        coordination.lease_expires_at = None

        coordination.last_result = "ROUTE_SAVED"

        result = {

            "route_id": replacement.id,

            "dispatch_id": replacement.dispatch_id,

            "leg": replacement.leg,

            "version": replacement.version,

            "status": replacement.status,
        }

    return result
