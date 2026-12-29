from dataclasses import dataclass
from datetime import timedelta
from uuid import uuid4

from app.models import (
    AmbulanceDispatch as Dispatch,
    AmbulanceActiveReservation as Reservation,
    AmbulanceRouteState as State,
)

from app.models.ambulance import utc_now

from app.services.ambulance_reroute import (
    RerouteState,
    REROUTE_COOLDOWN_SECONDS,
    record_attempt,
)

VALID_LEGS = {
    "TO_VICTIM",
    "TO_HOSPITAL",
}

LEASE_SECONDS = 30


@dataclass(frozen=True)
class LeaseResult:

    acquired: bool

    reason: str

    token: str | None = None


def lock_state(
    db,
    dispatch_id,
    leg,
    create=False,
):

    if leg not in VALID_LEGS:

        raise ValueError("Invalid navigation leg")

    dispatch = db.get(
        Dispatch,
        dispatch_id,
        populate_existing=True,
        with_for_update=True,
    )

    if dispatch is None:

        return None

    reservation = db.get(
        Reservation,
        dispatch_id,
        populate_existing=True,
        with_for_update=True,
    )

    if reservation is None:

        return None

    if (
        reservation.accident_id != dispatch.accident_id
        or reservation.ambulance_id != dispatch.ambulance_id
        or reservation.driver_user_id != dispatch.driver_user_id
    ):

        return None

    allowed_statuses = {

        "TO_VICTIM": {
            "ASSIGNED",
            "EN_ROUTE_TO_VICTIM",
        },

        "TO_HOSPITAL": {
            "PATIENT_PICKED_UP",
            "EN_ROUTE_TO_HOSPITAL",
        },
    }

    if dispatch.status not in allowed_statuses[leg]:

        return None

    row = db.query(State).filter_by(
        dispatch_id=dispatch_id,
        leg=leg,
    ).populate_existing().with_for_update().first()

    if row is None and create:

        row = State(
            dispatch_id=dispatch_id,
            leg=leg,
        )

        db.add(row)

        db.flush()

    return row


def read_decision_state(row):

    return RerouteState(

        route_id=row.route_id,

        tracking_session_id=row.tracking_session_id,

        last_sequence=row.last_sequence,

        last_captured_at=row.last_captured_at,

        consecutive_deviations=row.consecutive_deviations,

        previous_travelled_m=row.previous_travelled_m,

        last_attempt_at=row.last_attempt_at,
    )


def write_decision_state(row, state):

    row.route_id = state.route_id

    row.tracking_session_id = state.tracking_session_id

    row.last_sequence = state.last_sequence

    row.last_captured_at = state.last_captured_at

    row.consecutive_deviations = state.consecutive_deviations

    row.previous_travelled_m = state.previous_travelled_m

    row.last_attempt_at = state.last_attempt_at


def acquire_locked_lease(row, now):

    # Caller must hold the dispatch and state row locks.

    if (
        row.lease_token is not None
        and row.lease_expires_at is not None
        and row.lease_expires_at > now
    ):

        return LeaseResult(
            False,
            "REQUEST_IN_PROGRESS",
        )

    if row.last_attempt_at is not None:

        elapsed = (
            now - row.last_attempt_at
        ).total_seconds()

        if elapsed < REROUTE_COOLDOWN_SECONDS:

            return LeaseResult(
                False,
                "REROUTE_COOLDOWN",
            )

    token = str(uuid4())

    updated_state = record_attempt(
        read_decision_state(row),
        now,
    )

    write_decision_state(
        row,
        updated_state,
    )

    row.lease_token = token

    row.lease_expires_at = (
        now + timedelta(seconds=LEASE_SECONDS)
    )

    row.last_result = "REQUEST_STARTED"

    return LeaseResult(
        True,
        "LEASE_ACQUIRED",
        token,
    )


def acquire_route_lease(
    db,
    dispatch_id,
    leg,
    now=None,
):

    with db.begin():

        row = lock_state(
            db,
            dispatch_id,
            leg,
            create=True,
        )

        if row is None:

            return LeaseResult(
                False,
                "RESCUE_UNAVAILABLE",
            )

        return acquire_locked_lease(
            row,
            now or utc_now(),
        )


def finish_route_lease(
    db,
    dispatch_id,
    leg,
    token,
    outcome,
):

    if not token:

        return False

    if (
        not isinstance(outcome, str)
        or len(outcome) > 80
    ):

        raise ValueError("Invalid lease outcome")

    with db.begin():

        row = db.query(State).filter_by(
            dispatch_id=dispatch_id,
            leg=leg,
        ).populate_existing().with_for_update().first()

        if (
            row is None
            or row.lease_token != token
        ):

            return False

        row.lease_token = None

        row.lease_expires_at = None

        row.last_result = outcome

        return True


def verify_locked_lease(
    db,
    dispatch_id,
    leg,
    token,
    now,
):

    if not token:

        return False

    row = db.query(State).filter_by(
        dispatch_id=dispatch_id,
        leg=leg,
    ).populate_existing().with_for_update().first()

    return (

        row is not None

        and row.lease_token == token

        and row.lease_expires_at is not None

        and row.lease_expires_at > now
    )
