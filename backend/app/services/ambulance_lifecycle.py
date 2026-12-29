from dataclasses import dataclass


class LifecycleError(ValueError):

    pass


@dataclass(frozen=True)
class Transition:

    previous_status: str

    next_status: str

    actor_type: str

    timestamp_field: str | None = None

    requires_arrival_check: bool = False

    releases_reservation: bool = False

    navigation_leg: str | None = None


TRANSITIONS = {

    "ACCEPT_RESCUE": Transition(
        previous_status="ASSIGNED",
        next_status="EN_ROUTE_TO_VICTIM",
        actor_type="DRIVER",
        timestamp_field="accepted_at",
        navigation_leg="TO_VICTIM",
    ),

    "ARRIVE_AT_VICTIM": Transition(
        previous_status="EN_ROUTE_TO_VICTIM",
        next_status="ARRIVED_AT_VICTIM",
        actor_type="DRIVER",
        timestamp_field="victim_arrived_at",
        requires_arrival_check=True,
    ),

    "PICK_UP_PATIENT": Transition(
        previous_status="ARRIVED_AT_VICTIM",
        next_status="PATIENT_PICKED_UP",
        actor_type="DRIVER",
        timestamp_field="picked_up_at",
        navigation_leg="TO_HOSPITAL",
    ),

    "START_HOSPITAL_TRANSPORT": Transition(
        previous_status="PATIENT_PICKED_UP",
        next_status="EN_ROUTE_TO_HOSPITAL",
        actor_type="DRIVER",
        navigation_leg="TO_HOSPITAL",
    ),

    "ARRIVE_AT_HOSPITAL": Transition(
        previous_status="EN_ROUTE_TO_HOSPITAL",
        next_status="ARRIVED_AT_HOSPITAL",
        actor_type="DRIVER",
        timestamp_field="hospital_arrived_at",
        requires_arrival_check=True,
    ),

    "REQUEST_HANDOVER": Transition(
        previous_status="ARRIVED_AT_HOSPITAL",
        next_status="HANDOVER_PENDING",
        actor_type="DRIVER",
    ),

    "CONFIRM_HANDOVER": Transition(
        previous_status="HANDOVER_PENDING",
        next_status="COMPLETED",
        actor_type="HOSPITAL",
        timestamp_field="completed_at",
        releases_reservation=True,
    ),
}


TERMINAL_STATES = frozenset({

    "COMPLETED",

    "CANCELLED",

    "REPLACED",

})


def validate_transition(
    current_status,
    action,
    actor_type,
    current_revision,
    expected_revision,
):

    if (
        type(current_revision) is not int
        or current_revision < 1
        or type(expected_revision) is not int
        or expected_revision < 1
    ):

        raise LifecycleError(
            "INVALID_REVISION"
        )

    if (
        current_revision
        != expected_revision
    ):

        raise LifecycleError(
            "REVISION_CONFLICT"
        )

    if current_status in TERMINAL_STATES:

        raise LifecycleError(
            "RESCUE_ALREADY_TERMINATED"
        )

    transition = TRANSITIONS.get(action)

    if transition is None:

        raise LifecycleError(
            "UNKNOWN_RESCUE_ACTION"
        )

    if actor_type != transition.actor_type:

        raise LifecycleError(
            "ACTION_NOT_AUTHORIZED"
        )

    if (
        current_status
        != transition.previous_status
    ):

        raise LifecycleError(
            "INVALID_STATUS_TRANSITION"
        )

    return transition


def available_actions(
    current_status,
    actor_type,
):

    if current_status in TERMINAL_STATES:

        return []

    return [

        action

        for action, transition
        in TRANSITIONS.items()

        if (
            transition.previous_status
            == current_status

            and transition.actor_type
            == actor_type
        )
    ]
