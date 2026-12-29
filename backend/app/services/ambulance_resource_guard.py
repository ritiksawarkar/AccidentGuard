from dataclasses import dataclass

from sqlalchemy import or_

from app.models import (
    User,
    Hospital,
    Ambulance,
    AmbulanceActiveReservation,
    AmbulanceDriverAssignment,
    HospitalDriverMembership,
)

from app.models.ambulance_transfer import (
    AmbulancePatientTransfer,
    AmbulanceTransferReservation,
)


@dataclass(frozen=True)
class ResourceConflict:

    reservation_type: str

    reservation_id: int

    ambulance_id: int

    driver_user_id: int


def lock_row(db, model, **identity):

    return (
        db.query(model)
        .filter_by(**identity)
        .populate_existing()
        .with_for_update()
        .first()
    )


def lock_resource_rows(
    db,
    hospital_ids,
    ambulance_ids,
    driver_user_ids,
):

    # Every reservation writer must follow
    # the same resource locking order.
    #
    # Parent accident locks must be acquired
    # by the caller before entering this helper.

    hospitals = {}

    drivers = {}

    memberships = {}

    ambulances = {}

    assignments = {}

    hospital_ids = sorted(
        set(hospital_ids)
    )

    ambulance_ids = sorted(
        set(ambulance_ids)
    )

    driver_user_ids = sorted(
        set(driver_user_ids)
    )

    for hospital_id in hospital_ids:

        hospitals[hospital_id] = lock_row(
            db,
            Hospital,
            id=hospital_id,
        )

    for driver_id in driver_user_ids:

        drivers[driver_id] = lock_row(
            db,
            User,
            id=driver_id,
        )

    for hospital_id in hospital_ids:

        for driver_id in driver_user_ids:

            memberships[
                (hospital_id, driver_id)
            ] = lock_row(
                db,
                HospitalDriverMembership,
                hospital_id=hospital_id,
                user_id=driver_id,
            )

    for ambulance_id in ambulance_ids:

        ambulances[ambulance_id] = lock_row(
            db,
            Ambulance,
            id=ambulance_id,
        )

    for ambulance_id in ambulance_ids:

        assignments[ambulance_id] = lock_row(
            db,
            AmbulanceDriverAssignment,
            ambulance_id=ambulance_id,
        )

    return {
        "hospitals": hospitals,
        "drivers": drivers,
        "memberships": memberships,
        "ambulances": ambulances,
        "assignments": assignments,
    }


def resource_conflicts(
    db,
    *,
    ambulance_id=None,
    driver_user_id=None,
):

    if (
        ambulance_id is None
        and driver_user_id is None
    ):

        raise ValueError(
            "Resource identity required"
        )

    normal_filters = []

    transfer_filters = []

    if ambulance_id is not None:

        normal_filters.append(
            AmbulanceActiveReservation.ambulance_id
            == ambulance_id
        )

        transfer_filters.append(
            AmbulanceTransferReservation.ambulance_id
            == ambulance_id
        )

    if driver_user_id is not None:

        normal_filters.append(
            AmbulanceActiveReservation.driver_user_id
            == driver_user_id
        )

        transfer_filters.append(
            AmbulanceTransferReservation.driver_user_id
            == driver_user_id
        )

    conflicts = []

    normal_rows = (
        db.query(AmbulanceActiveReservation)
        .filter(or_(*normal_filters))
        .order_by(
            AmbulanceActiveReservation.dispatch_id
        )
        .populate_existing()
        .with_for_update()
        .all()
    )

    for row in normal_rows:

        conflicts.append(
            ResourceConflict(
                reservation_type="DISPATCH",
                reservation_id=row.dispatch_id,
                ambulance_id=row.ambulance_id,
                driver_user_id=row.driver_user_id,
            )
        )

    transfer_rows = (
        db.query(AmbulanceTransferReservation)
        .filter(or_(*transfer_filters))
        .order_by(
            AmbulanceTransferReservation.transfer_id
        )
        .populate_existing()
        .with_for_update()
        .all()
    )

    for row in transfer_rows:

        conflicts.append(
            ResourceConflict(
                reservation_type="TRANSFER",
                reservation_id=row.transfer_id,
                ambulance_id=row.ambulance_id,
                driver_user_id=row.driver_user_id,
            )
        )

    return conflicts


def resource_is_busy(
    db,
    *,
    ambulance_id=None,
    driver_user_id=None,
):

    return bool(
        resource_conflicts(
            db,
            ambulance_id=ambulance_id,
            driver_user_id=driver_user_id,
        )
    )


def active_transfer_for_dispatch(
    db,
    dispatch_id,
):

    return lock_row(
        db,
        AmbulanceTransferReservation,
        original_dispatch_id=dispatch_id,
    )


def active_transfer_for_driver(
    db,
    driver_user_id,
):

    return lock_row(
        db,
        AmbulanceTransferReservation,
        driver_user_id=driver_user_id,
    )


def validate_transfer_reservation(
    transfer,
    reservation,
):

    if (
        transfer is None
        or reservation is None
    ):

        return False

    return (
        reservation.transfer_id
        == transfer.id

        and reservation.original_dispatch_id
        == transfer.original_dispatch_id

        and reservation.ambulance_id
        == transfer.replacement_ambulance_id

        and reservation.driver_user_id
        == transfer.replacement_driver_user_id

        and transfer.status not in (
            "COMPLETED",
            "CANCELLED",
        )
    )


def transfer_schema_enabled():

    import os

    return os.getenv(
        "AMBULANCE_TRANSFER_SCHEMA_READY",
        "false",
    ).lower() == "true"


def has_transfer_table(db):
    from sqlalchemy import inspect
    return transfer_schema_enabled() or inspect(db.connection()).has_table(AmbulanceTransferReservation.__tablename__)


def transfer_resource_is_busy(
    db,
    *,
    ambulance_id=None,
    driver_user_id=None,
):

    if (
        ambulance_id is None
        and driver_user_id is None
    ):

        raise ValueError(
            "Resource identity required"
        )

    # A rollout switch may stop new transfers, never release existing holds.
    if not has_transfer_table(db):
        return False

    filters = []

    if ambulance_id is not None:

        filters.append(
            AmbulanceTransferReservation.ambulance_id
            == ambulance_id
        )

    if driver_user_id is not None:

        filters.append(
            AmbulanceTransferReservation.driver_user_id
            == driver_user_id
        )

    return (
        db.query(AmbulanceTransferReservation)
        .filter(or_(*filters))
        .populate_existing()
        .with_for_update()
        .first()
        is not None
    )
