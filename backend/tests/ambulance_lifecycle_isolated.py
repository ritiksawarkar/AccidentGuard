import sys

from pathlib import Path

sys.path.insert(
    0,
    str(
        Path(__file__).resolve().parents[1]
    ),
)

from app.services.ambulance_lifecycle import (

    TRANSITIONS,

    TERMINAL_STATES,

    LifecycleError,

    validate_transition,

    available_actions,
)

passed = 0


def check(label, condition):

    global passed

    assert condition, label

    passed += 1

    print("PASS:", label)


def rejected(
    label,
    expected_error,
    status,
    action,
    actor,
    revision=1,
    expected_revision=1,
):

    try:

        validate_transition(
            status,
            action,
            actor,
            revision,
            expected_revision,
        )

    except LifecycleError as exc:

        check(
            label,
            str(exc) == expected_error,
        )

        return

    raise AssertionError(label)


sequence = [

    "ACCEPT_RESCUE",

    "ARRIVE_AT_VICTIM",

    "PICK_UP_PATIENT",

    "START_HOSPITAL_TRANSPORT",

    "ARRIVE_AT_HOSPITAL",

    "REQUEST_HANDOVER",

    "CONFIRM_HANDOVER",
]

status = "ASSIGNED"

revision = 1

for action in sequence:

    expected = TRANSITIONS[action]

    result = validate_transition(

        status,

        action,

        expected.actor_type,

        revision,

        revision,
    )

    check(
        "Valid transition: "
        + status
        + " -> "
        + result.next_status,

        result == expected,
    )

    check(
        "Correct available action: " + action,

        available_actions(
            status,
            expected.actor_type,
        ) == [action],
    )

    if action != "CONFIRM_HANDOVER":

        check(
            "Reservation preserved: " + action,

            not result.releases_reservation,
        )

    status = result.next_status

    revision += 1


check(
    "Full lifecycle reaches COMPLETED",
    status == "COMPLETED",
)

check(
    "Final revision increments correctly",
    revision == 8,
)

check(
    "Only hospital confirmation releases reservation",

    [
        action
        for action, transition
        in TRANSITIONS.items()
        if transition.releases_reservation
    ] == ["CONFIRM_HANDOVER"],
)

check(
    "Victim arrival requires location check",

    TRANSITIONS[
        "ARRIVE_AT_VICTIM"
    ].requires_arrival_check,
)

check(
    "Hospital arrival requires location check",

    TRANSITIONS[
        "ARRIVE_AT_HOSPITAL"
    ].requires_arrival_check,
)

check(
    "Pickup enables independent hospital routing",

    TRANSITIONS[
        "PICK_UP_PATIENT"
    ].navigation_leg == "TO_HOSPITAL",
)

rejected(
    "Driver cannot skip rescue acceptance",

    "INVALID_STATUS_TRANSITION",

    "ASSIGNED",

    "PICK_UP_PATIENT",

    "DRIVER",
)

rejected(
    "Driver cannot confirm patient handover",

    "ACTION_NOT_AUTHORIZED",

    "HANDOVER_PENDING",

    "CONFIRM_HANDOVER",

    "DRIVER",
)

rejected(
    "Hospital cannot confirm incomplete rescue",

    "INVALID_STATUS_TRANSITION",

    "ASSIGNED",

    "CONFIRM_HANDOVER",

    "HOSPITAL",
)

rejected(
    "Hospital cannot perform driver acceptance",

    "ACTION_NOT_AUTHORIZED",

    "ASSIGNED",

    "ACCEPT_RESCUE",

    "HOSPITAL",
)

rejected(
    "Victim cannot modify rescue lifecycle",

    "ACTION_NOT_AUTHORIZED",

    "ASSIGNED",

    "ACCEPT_RESCUE",

    "VICTIM",
)

rejected(
    "Unauthorized pause action blocked",

    "UNKNOWN_RESCUE_ACTION",

    "EN_ROUTE_TO_VICTIM",

    "PAUSE_TRIP",

    "DRIVER",
)

rejected(
    "Unauthorized end-trip action blocked",

    "UNKNOWN_RESCUE_ACTION",

    "EN_ROUTE_TO_HOSPITAL",

    "END_TRIP",

    "DRIVER",
)

rejected(
    "Outdated revision rejected",

    "REVISION_CONFLICT",

    "ASSIGNED",

    "ACCEPT_RESCUE",

    "DRIVER",

    revision=2,

    expected_revision=1,
)

rejected(
    "Invalid revision rejected",

    "INVALID_REVISION",

    "ASSIGNED",

    "ACCEPT_RESCUE",

    "DRIVER",

    revision=0,

    expected_revision=0,
)

for terminal in sorted(TERMINAL_STATES):

    rejected(

        "Terminal state cannot restart: "
        + terminal,

        "RESCUE_ALREADY_TERMINATED",

        terminal,

        "ACCEPT_RESCUE",

        "DRIVER",
    )

    check(

        "No driver actions in " + terminal,

        available_actions(
            terminal,
            "DRIVER",
        ) == [],
    )

    check(

        "No hospital actions in " + terminal,

        available_actions(
            terminal,
            "HOSPITAL",
        ) == [],
    )


for action, transition in TRANSITIONS.items():

    for wrong_status in {

        item.previous_status

        for item in TRANSITIONS.values()

    } - {transition.previous_status}:

        rejected(

            f"Invalid {action} from {wrong_status}",

            "INVALID_STATUS_TRANSITION",

            wrong_status,

            action,

            transition.actor_type,
        )


print("\n=== FINAL RESULT ===")
print("Total checks:", passed)
print("Failed checks: 0")
print("RESCUE LIFECYCLE STATE MACHINE: PASS")
print("Database writes: 0")
print("External API requests: 0")
