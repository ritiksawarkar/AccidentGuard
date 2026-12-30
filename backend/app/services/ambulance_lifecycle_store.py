import json
from app.services.assisted_rescue_policy import (
    enabled as assisted_enabled, valid_attestation, gps_failure_allows_assistance,
)

from app.models import (
    Accident,
    Hospital,
    User,
    Ambulance,
    AmbulanceDispatch as Dispatch,
    AmbulanceActiveReservation as Reservation,
    AmbulanceDriverAssignment as Assignment,
    HospitalDriverMembership as Membership,
    AmbulanceLatestLocation as Latest,
    AmbulanceStatusHistory as History,
)

from app.models.ambulance import utc_now

from app.routers.ambulance_drivers import (
    hospital_approved,
)

from app.services.ambulance_lifecycle import (
    LifecycleError,
    validate_transition,
    available_actions,
)

from app.services.ambulance_arrival import (
    verify_arrival,
)

from app.services.ambulance_route_retirement import retire_completed_routes

from app.services.ambulance_route_store import (
    locked,
)


def apply_driver_action(
    db,
    dispatch_id,
    driver_user_id,
    action,
    expected_revision,
    now=None,
    *,
    problem_type=None,
    problem_details=None,
    assisted_hospital_id=None,
    assisted_reason=None,
    driver_contact_confirmed=False,
):

    with db.begin():

        initial = db.get(
            Dispatch,
            dispatch_id,
        )

        if initial is None:

            raise LifecycleError(
                "RESCUE_UNAVAILABLE"
            )

        accident_id = initial.accident_id

        hospital_id = initial.hospital_id

        accident = locked(
            db,
            Accident,
            accident_id,
        )

        hospital = locked(
            db,
            Hospital,
            hospital_id,
        )

        dispatch = locked(
            db,
            Dispatch,
            dispatch_id,
        )

        if (
            accident is None
            or dispatch is None
            or dispatch.accident_id != accident_id
            or dispatch.hospital_id != hospital_id
            or dispatch.driver_user_id != driver_user_id
        ):

            raise LifecycleError(
                "RESCUE_UNAVAILABLE"
            )

        if (
            hospital is None
            or not hospital.is_active
            or not hospital_approved(hospital.id)
        ):

            raise LifecycleError(
                "RESCUE_UNAVAILABLE"
            )

        reservation = locked(
            db,
            Reservation,
            dispatch.id,
        )

        if (
            reservation is None
            or reservation.accident_id != dispatch.accident_id
            or reservation.ambulance_id != dispatch.ambulance_id
            or reservation.driver_user_id != dispatch.driver_user_id
        ):

            raise LifecycleError(
                "RESERVATION_UNAVAILABLE"
            )

        ambulance = locked(
            db,
            Ambulance,
            dispatch.ambulance_id,
        )

        driver = locked(
            db,
            User,
            driver_user_id,
        )

        assignment = locked(
            db,
            Assignment,
            dispatch.ambulance_id,
        )

        membership = db.query(
            Membership
        ).filter_by(
            hospital_id=hospital_id,
            user_id=driver_user_id,
        ).populate_existing().with_for_update().first()

        if (
            ambulance is None
            or not ambulance.is_active
            or ambulance.fleet_status != "OPERATIONAL"
            or ambulance.hospital_id != hospital_id
            or driver is None
            or not driver.is_active
            or assignment is None
            or assignment.hospital_id != hospital_id
            or assignment.driver_user_id != driver_user_id
            or membership is None
            or membership.status != "ACCEPTED"
            or membership.duty_status != "ON_DUTY"
        ):

            raise LifecycleError(
                "DRIVER_NOT_AUTHORIZED"
            )


        assisted = assisted_hospital_id is not None
        if assisted:
            if (not assisted_enabled() or action not in {"ARRIVE_AT_VICTIM", "ARRIVE_AT_HOSPITAL"}
                    or assisted_hospital_id != hospital_id
                    or (action == "ARRIVE_AT_HOSPITAL" and dispatch.receiving_hospital_id != hospital_id)
                    or not valid_attestation(assisted_reason, driver_contact_confirmed)):
                raise LifecycleError("ASSISTED_ARRIVAL_NOT_ALLOWED")

        if action == "REPORT_PROBLEM":

            return report_rescue_problem(

                db,

                dispatch,

                driver_user_id,

                expected_revision,

                problem_type,

                problem_details,

                now or utc_now(),
            )

        transition = validate_transition(

            dispatch.status,

            action,

            "DRIVER",

            dispatch.revision,

            expected_revision,
        )

        # Hospital completion is intentionally excluded
        # from this driver-only transaction service.

        if transition.releases_reservation:

            raise LifecycleError(
                "ACTION_NOT_AUTHORIZED"
            )

        latest = None

        receiving = None

        if transition.requires_arrival_check:

            latest = locked(
                db,
                Latest,
                ambulance.id,
            )

            if action == "ARRIVE_AT_HOSPITAL":

                receiving = locked(
                    db,
                    Hospital,
                    dispatch.receiving_hospital_id,
                )

                if (
                    receiving is None
                    or not hospital_approved(receiving.id)
                ):

                    raise LifecycleError(
                        "DESTINATION_UNAVAILABLE"
                    )

        timestamp = now or utc_now()

        arrival = None

        if transition.requires_arrival_check:

            arrival = verify_arrival(

                dispatch,

                latest,

                assignment,

                membership,

                action,

                receiving_hospital=receiving,

                now=timestamp,
            )

            if assisted:
                if arrival.verified:
                    raise LifecycleError("NORMAL_ARRIVAL_AVAILABLE")
                if not gps_failure_allows_assistance(arrival.reason, latest, arrival=True):
                    raise LifecycleError(arrival.reason)
            elif not arrival.verified:
                raise LifecycleError(arrival.reason)

        previous_status = dispatch.status

        dispatch.status = (
            transition.next_status
        )

        dispatch.revision += 1

        dispatch.updated_at = timestamp

        if transition.timestamp_field:

            setattr(

                dispatch,

                transition.timestamp_field,

                timestamp,
            )

        history_reason = {
            "action": action
        }

        if assisted:
            history_reason["arrival"] = {
                "verified": False,
                "method": "HOSPITAL_ATTESTED_DRIVER_CONTACT",
                "gps_failure": arrival.reason,
                "driver_user_id": driver_user_id,
                "reason": assisted_reason.strip(),
            }
        elif arrival is not None:

            history_reason["arrival"] = {

                "verified": True,

                "distance_m": arrival.distance_m,

                "accuracy_m": arrival.accuracy_m,

                "allowed_radius_m": (
                    arrival.allowed_radius_m
                ),

                "gps_age_seconds": (
                    arrival.gps_age_seconds
                ),

                "gps_sequence": latest.sequence_number,
            }

        db.add(
            History(

                dispatch_id=dispatch.id,

                previous_status=previous_status,

                new_status=dispatch.status,

                actor_type="HOSPITAL" if assisted else "DRIVER",

                actor_user_id=None if assisted else driver_user_id,

                actor_hospital_id=assisted_hospital_id if assisted else None,

                revision=dispatch.revision,

                reason=json.dumps(
                    history_reason
                ),

                created_at=timestamp,
            )
        )

        db.flush()

        result = {

            "dispatch_id": dispatch.id,

            "previous_status": previous_status,

            "status": dispatch.status,

            "revision": dispatch.revision,

            "reservation_released": False,

            "navigation_leg": (
                transition.navigation_leg
            ),

            "available_actions": available_actions(
                dispatch.status,
                "DRIVER",
            ),

            "assisted_arrival": assisted,
            "arrival_verified": (
                arrival.verified
                if arrival is not None
                else None
            ),
        }

    return result


from app.models import HospitalEmergencyAlert


def confirm_handover(
    db,
    dispatch_id,
    hospital_id,
    expected_revision,
    now=None,
):

    with db.begin():

        initial = db.get(
            Dispatch,
            dispatch_id,
        )

        if initial is None:

            raise LifecycleError(
                "RESCUE_UNAVAILABLE"
            )

        accident_id = initial.accident_id

        owner_hospital_id = initial.hospital_id

        receiving_hospital_id = (
            initial.receiving_hospital_id
        )

        accident = locked(
            db,
            Accident,
            accident_id,
        )

        hospitals = {}

        for identity in sorted({
            owner_hospital_id,
            receiving_hospital_id,
        }):

            hospitals[identity] = locked(
                db,
                Hospital,
                identity,
            )

        dispatch = locked(
            db,
            Dispatch,
            dispatch_id,
        )

        if (
            accident is None
            or dispatch is None
            or dispatch.accident_id != accident_id
            or dispatch.hospital_id != owner_hospital_id
            or dispatch.receiving_hospital_id
            != receiving_hospital_id
            or hospital_id != receiving_hospital_id
        ):

            raise LifecycleError(
                "RESCUE_UNAVAILABLE"
            )

        receiving = hospitals.get(
            receiving_hospital_id
        )

        if (
            receiving is None
            or not receiving.is_active
            or not hospital_approved(receiving.id)
        ):

            raise LifecycleError(
                "RESCUE_UNAVAILABLE"
            )

        # Safe replay if the original confirmation
        # committed but its HTTP response was lost.

        if (
            dispatch.status == "COMPLETED"
            and dispatch.revision == expected_revision + 1
        ):

            previous = db.query(
                History
            ).filter_by(
                dispatch_id=dispatch.id,
                revision=dispatch.revision,
                previous_status="HANDOVER_PENDING",
                new_status="COMPLETED",
                actor_type="HOSPITAL",
                actor_hospital_id=hospital_id,
            ).populate_existing().with_for_update().first()

            if (
                previous is not None
                and locked(
                    db, Reservation, dispatch.id
                ) is None
            ):

                return {
                    "dispatch_id": dispatch.id,
                    "status": "COMPLETED",
                    "revision": dispatch.revision,
                    "reservation_released": True,
                    "replayed": True,
                }

        transition = validate_transition(

            dispatch.status,

            "CONFIRM_HANDOVER",

            "HOSPITAL",

            dispatch.revision,

            expected_revision,
        )

        reservation = locked(
            db,
            Reservation,
            dispatch.id,
        )

        if (
            reservation is None
            or reservation.accident_id != dispatch.accident_id
            or reservation.ambulance_id != dispatch.ambulance_id
            or reservation.driver_user_id != dispatch.driver_user_id
        ):

            raise LifecycleError(
                "RESERVATION_UNAVAILABLE"
            )

        if (
            dispatch.accepted_at is None
            or dispatch.victim_arrived_at is None
            or dispatch.picked_up_at is None
            or dispatch.hospital_arrived_at is None
        ):

            raise LifecycleError(
                "INCOMPLETE_RESCUE_HISTORY"
            )

        alert = locked(
            db,
            HospitalEmergencyAlert,
            dispatch.alert_id,
        )

        if (
            alert is None
            or alert.accident_id != dispatch.accident_id
            or alert.hospital_id != dispatch.hospital_id
            or alert.status != "DISPATCHED"
            or not accident.status.startswith(
                "ambulance_dispatched"
            )
        ):

            raise LifecycleError(
                "LEGACY_RESCUE_STATE_CONFLICT"
            )

        timestamp = now or utc_now()

        if timestamp < dispatch.hospital_arrived_at:

            raise LifecycleError(
                "INVALID_COMPLETION_TIMESTAMP"
            )

        previous_status = dispatch.status

        dispatch.status = transition.next_status

        dispatch.revision += 1

        dispatch.handover_at = timestamp

        dispatch.completed_at = timestamp

        dispatch.updated_at = timestamp

        alert.status = "ADMITTED"

        if hasattr(alert, "admitted_at"):

            alert.admitted_at = timestamp

        accident.status = "patient_admitted"

        db.add(
            History(

                dispatch_id=dispatch.id,

                previous_status=previous_status,

                new_status="COMPLETED",

                actor_type="HOSPITAL",

                actor_user_id=None,

                actor_hospital_id=hospital_id,

                revision=dispatch.revision,

                reason=json.dumps({
                    "action": "CONFIRM_HANDOVER",
                    "receiving_hospital_id": hospital_id,
                    "reservation_released": True,
                }),

                created_at=timestamp,
            )
        )

        # Registered fleet availability is based on
        # reservations, not legacy ambulance counters.

        retire_completed_routes(db, dispatch, timestamp)
        db.delete(reservation)

        db.flush()

        result = {

            "dispatch_id": dispatch.id,

            "status": dispatch.status,

            "revision": dispatch.revision,

            "reservation_released": True,

            "replayed": False,
        }

    return result


PROBLEM_TYPES = frozenset({

    "BREAKDOWN",

    "AMBULANCE_ACCIDENT",
})


PROBLEM_REPORTABLE_STATES = frozenset({

    "ASSIGNED",

    "EN_ROUTE_TO_VICTIM",

    "ARRIVED_AT_VICTIM",

    "PATIENT_PICKED_UP",

    "EN_ROUTE_TO_HOSPITAL",
})


def report_rescue_problem(
    db,
    dispatch,
    driver_user_id,
    expected_revision,
    problem_type,
    problem_details,
    timestamp,
):

    if problem_type not in PROBLEM_TYPES:

        raise LifecycleError(
            "INVALID_PROBLEM_TYPE"
        )

    if (
        type(expected_revision) is not int
        or expected_revision < 1
    ):

        raise LifecycleError(
            "INVALID_REVISION"
        )

    details = problem_details or ""

    if (
        not isinstance(details, str)
        or len(details) > 500
    ):

        raise LifecycleError(
            "INVALID_PROBLEM_DETAILS"
        )

    details = details.strip()

    if (
        dispatch.status == "ASSISTANCE_REQUIRED"
        and dispatch.revision == expected_revision + 1
    ):

        previous = db.query(
            History
        ).filter_by(
            dispatch_id=dispatch.id,
            revision=dispatch.revision,
            actor_type="DRIVER",
            actor_user_id=driver_user_id,
            new_status="ASSISTANCE_REQUIRED",
        ).populate_existing().with_for_update().first()

        if previous is not None:

            recorded = json.loads(
                previous.reason
            )

            if (
                recorded.get("problem_type") == problem_type
                and recorded.get("details") == details
            ):

                return {

                    "dispatch_id": dispatch.id,

                    "status": dispatch.status,

                    "revision": dispatch.revision,

                    "problem_type": problem_type,

                    "reservation_released": False,

                    "replacement_required": True,

                    "replayed": True,
                }

    if dispatch.revision != expected_revision:

        raise LifecycleError(
            "REVISION_CONFLICT"
        )

    if dispatch.status not in PROBLEM_REPORTABLE_STATES:

        raise LifecycleError(
            "INVALID_STATUS_TRANSITION"
        )

    previous_status = dispatch.status

    dispatch.status = "ASSISTANCE_REQUIRED"

    dispatch.revision += 1

    dispatch.updated_at = timestamp

    db.add(
        History(

            dispatch_id=dispatch.id,

            previous_status=previous_status,

            new_status=dispatch.status,

            actor_type="DRIVER",

            actor_user_id=driver_user_id,

            actor_hospital_id=None,

            revision=dispatch.revision,

            reason=json.dumps({

                "action": "REPORT_PROBLEM",

                "problem_type": problem_type,

                "details": details,

                "previous_rescue_status": previous_status,

                "patient_already_picked_up": (
                    dispatch.picked_up_at is not None
                ),

                "replacement_required": True,
            }),

            created_at=timestamp,
        )
    )

    db.flush()

    return {

        "dispatch_id": dispatch.id,

        "previous_status": previous_status,

        "status": dispatch.status,

        "revision": dispatch.revision,

        "problem_type": problem_type,

        "reservation_released": False,

        "replacement_required": True,

        "replayed": False,
    }
