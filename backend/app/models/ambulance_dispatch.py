from sqlalchemy import (
    Column,
    Integer,
    String,
    DateTime,
    Float,
    Text,
    ForeignKey,
    ForeignKeyConstraint,
    UniqueConstraint,
    Index,
)

from app.database import Base
from app.models.ambulance import utc_now


class AmbulanceDispatch(Base):

    __tablename__ = "ambulance_dispatches"

    id = Column(
        Integer, primary_key=True, autoincrement=True
    )

    accident_id = Column(
        Integer,
        ForeignKey("accidents.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    alert_id = Column(
        Integer,
        ForeignKey(
            "hospital_emergency_alerts.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )

    hospital_id = Column(
        Integer,
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    receiving_hospital_id = Column(
        Integer,
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    ambulance_id = Column(Integer, nullable=False)

    driver_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    request_id = Column(
        String(36), nullable=False, unique=True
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

    victim_latitude = Column(Float, nullable=True)
    victim_longitude = Column(Float, nullable=True)

    victim_location_at = Column(DateTime, nullable=True)
    victim_accuracy_m = Column(Float, nullable=True)

    assigned_at = Column(
        DateTime, nullable=False, default=utc_now
    )

    accepted_at = Column(DateTime, nullable=True)
    victim_arrived_at = Column(DateTime, nullable=True)
    picked_up_at = Column(DateTime, nullable=True)
    hospital_arrived_at = Column(DateTime, nullable=True)
    handover_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    cancelled_at = Column(DateTime, nullable=True)

    replaced_dispatch_id = Column(
        Integer,
        ForeignKey(
            "ambulance_dispatches.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    notes = Column(Text, nullable=True)

    updated_at = Column(
        DateTime,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["ambulance_id", "hospital_id"],
            ["ambulances.id", "ambulances.hospital_id"],
            name="fk_dispatch_ambulance_hospital",
            ondelete="RESTRICT",
        ),

        UniqueConstraint(
            "id",
            "accident_id",
            "ambulance_id",
            "driver_user_id",
            name="uq_dispatch_identity",
        ),

        Index(
            "ix_dispatch_hospital_status",
            "hospital_id", "status",
        ),

        Index(
            "ix_dispatch_ambulance_status",
            "ambulance_id", "status",
        ),
    )


class AmbulanceActiveReservation(Base):

    __tablename__ = "ambulance_active_reservations"

    dispatch_id = Column(
        Integer, primary_key=True
    )

    accident_id = Column(
        Integer, nullable=False, unique=True
    )

    ambulance_id = Column(
        Integer, nullable=False, unique=True
    )

    driver_user_id = Column(
        Integer, nullable=False, unique=True
    )

    reserved_at = Column(
        DateTime, nullable=False, default=utc_now
    )

    __table_args__ = (
        ForeignKeyConstraint(
            [
                "dispatch_id",
                "accident_id",
                "ambulance_id",
                "driver_user_id",
            ],
            [
                "ambulance_dispatches.id",
                "ambulance_dispatches.accident_id",
                "ambulance_dispatches.ambulance_id",
                "ambulance_dispatches.driver_user_id",
            ],
            name="fk_reservation_dispatch_identity",
            ondelete="RESTRICT",
        ),
    )


class AmbulanceStatusHistory(Base):

    __tablename__ = "ambulance_status_history"

    id = Column(
        Integer, primary_key=True, autoincrement=True
    )

    dispatch_id = Column(
        Integer,
        ForeignKey(
            "ambulance_dispatches.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    previous_status = Column(String(40), nullable=True)
    new_status = Column(String(40), nullable=False)

    actor_type = Column(String(20), nullable=False)

    actor_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    actor_hospital_id = Column(
        Integer,
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=True,
    )

    reason = Column(Text, nullable=True)

    revision = Column(Integer, nullable=False)

    created_at = Column(
        DateTime, nullable=False, default=utc_now
    )

    __table_args__ = (
        UniqueConstraint(
            "dispatch_id",
            "revision",
            name="uq_dispatch_history_revision",
        ),

        Index(
            "ix_dispatch_history_created",
            "dispatch_id", "created_at",
        ),
    )
