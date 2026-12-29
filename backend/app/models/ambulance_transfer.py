from sqlalchemy import (
    Column,
    Integer,
    String,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    UniqueConstraint,
    Index,
)

from app.database import Base

from app.models.ambulance import utc_now


class AmbulancePatientTransfer(Base):

    __tablename__ = "ambulance_patient_transfers"

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    original_dispatch_id = Column(
        Integer,
        ForeignKey(
            "ambulance_dispatches.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )

    hospital_id = Column(
        Integer,
        ForeignKey(
            "hospitals.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    replacement_ambulance_id = Column(
        Integer,
        nullable=False,
    )

    replacement_driver_user_id = Column(
        Integer,
        ForeignKey(
            "users.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    replacement_dispatch_id = Column(
        Integer,
        ForeignKey(
            "ambulance_dispatches.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
        unique=True,
    )

    request_id = Column(
        String(36),
        nullable=False,
        unique=True,
    )

    status = Column(
        String(40),
        nullable=False,
        default="ASSIGNED",
        server_default="ASSIGNED",
    )

    revision = Column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )

    original_dispatch_revision = Column(
        Integer,
        nullable=False,
    )

    transfer_latitude = Column(
        Float(53),
        nullable=False,
    )

    transfer_longitude = Column(
        Float(53),
        nullable=False,
    )

    transfer_accuracy_m = Column(
        Float,
        nullable=True,
    )

    transfer_location_at = Column(
        DateTime,
        nullable=True,
    )

    location_source = Column(
        String(40),
        nullable=False,
    )

    assigned_at = Column(
        DateTime,
        nullable=False,
        default=utc_now,
    )

    accepted_at = Column(
        DateTime,
        nullable=True,
    )

    departed_at = Column(
        DateTime,
        nullable=True,
    )

    arrived_at = Column(
        DateTime,
        nullable=True,
    )

    patient_received_at = Column(
        DateTime,
        nullable=True,
    )

    confirmed_by_hospital_at = Column(
        DateTime,
        nullable=True,
    )

    completed_at = Column(
        DateTime,
        nullable=True,
    )

    cancelled_at = Column(
        DateTime,
        nullable=True,
    )

    cancellation_reason = Column(
        String(500),
        nullable=True,
    )

    updated_at = Column(
        DateTime,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    __table_args__ = (

        ForeignKeyConstraint(
            [
                "replacement_ambulance_id",
                "hospital_id",
            ],
            [
                "ambulances.id",
                "ambulances.hospital_id",
            ],
            name="fk_transfer_ambulance_hospital",
            ondelete="RESTRICT",
        ),

        ForeignKeyConstraint(
            [
                "hospital_id",
                "replacement_driver_user_id",
            ],
            [
                "hospital_driver_memberships.hospital_id",
                "hospital_driver_memberships.user_id",
            ],
            name="fk_transfer_driver_membership",
            ondelete="RESTRICT",
        ),

        UniqueConstraint(
            "id",
            "original_dispatch_id",
            "replacement_ambulance_id",
            "replacement_driver_user_id",
            name="uq_transfer_identity",
        ),

        Index(
            "ix_transfer_hospital_status",
            "hospital_id",
            "status",
        ),
    )


class AmbulanceTransferReservation(Base):

    __tablename__ = "ambulance_transfer_reservations"

    transfer_id = Column(
        Integer,
        primary_key=True,
    )

    original_dispatch_id = Column(
        Integer,
        nullable=False,
        unique=True,
    )

    ambulance_id = Column(
        Integer,
        nullable=False,
        unique=True,
    )

    driver_user_id = Column(
        Integer,
        nullable=False,
        unique=True,
    )

    reserved_at = Column(
        DateTime,
        nullable=False,
        default=utc_now,
    )

    __table_args__ = (

        ForeignKeyConstraint(
            [
                "transfer_id",
                "original_dispatch_id",
                "ambulance_id",
                "driver_user_id",
            ],
            [
                "ambulance_patient_transfers.id",
                "ambulance_patient_transfers.original_dispatch_id",
                "ambulance_patient_transfers.replacement_ambulance_id",
                "ambulance_patient_transfers.replacement_driver_user_id",
            ],
            name="fk_transfer_reservation_identity",
            ondelete="RESTRICT",
        ),
    )
