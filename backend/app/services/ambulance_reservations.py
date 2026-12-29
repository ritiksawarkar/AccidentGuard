from sqlalchemy import or_

from app.models import (
    Ambulance,
    AmbulanceDispatch,
    AmbulanceActiveReservation,
)


def active_reservation(
    db,
    accident_id=None,
    ambulance_id=None,
    driver_user_id=None,
):

    filters = []

    if accident_id is not None:
        filters.append(
            AmbulanceActiveReservation.accident_id == accident_id
        )

    if ambulance_id is not None:
        filters.append(
            AmbulanceActiveReservation.ambulance_id == ambulance_id
        )

    if driver_user_id is not None:
        filters.append(
            AmbulanceActiveReservation.driver_user_id == driver_user_id
        )

    if not filters:
        raise ValueError("Reservation identity required")

    return db.query(
        AmbulanceActiveReservation
    ).filter(
        or_(*filters)
    ).populate_existing().with_for_update().first()


def registered_ambulance_exists(db, registration):

    key = registration.upper().replace(" ", "").replace("-", "")

    return db.query(Ambulance.id).filter_by(
        registration_key=key
    ).with_for_update().first() is not None


def managed_hospital(db, hospital_id):

    return db.query(Ambulance.id).filter_by(
        hospital_id=hospital_id
    ).with_for_update().first() is not None


def managed_dispatch_exists(db, accident_id):

    return db.query(AmbulanceDispatch.id).filter_by(
        accident_id=accident_id
    ).with_for_update().first() is not None
