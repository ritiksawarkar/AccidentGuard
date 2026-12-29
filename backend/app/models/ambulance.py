from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    Integer,
    String,
    Boolean,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    ForeignKeyConstraint,
    Index,
    text,
)

from app.database import Base


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Ambulance(Base):
    __tablename__ = "ambulances"

    id = Column(Integer, primary_key=True, autoincrement=True)

    hospital_id = Column(
        Integer,
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    registration_number = Column(String(50), nullable=False)
    registration_key = Column(String(50), nullable=False, unique=True)

    display_name = Column(String(100), nullable=True)
    ambulance_type = Column(String(30), nullable=False)

    fleet_status = Column(
        String(30),
        nullable=False,
        default="OPERATIONAL",
        server_default="OPERATIONAL",
    )

    is_active = Column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )

    created_at = Column(DateTime, nullable=False, default=utc_now)
    updated_at = Column(
        DateTime, nullable=False,
        default=utc_now, onupdate=utc_now,
    )

    __table_args__ = (
        UniqueConstraint(
            "id", "hospital_id",
            name="uq_ambulance_hospital",
        ),
    )


class HospitalDriverMembership(Base):
    __tablename__ = "hospital_driver_memberships"

    id = Column(Integer, primary_key=True, autoincrement=True)

    hospital_id = Column(
        Integer,
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )

    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    status = Column(
        String(30),
        nullable=False,
        default="PENDING",
        server_default="PENDING",
    )

    duty_status = Column(
        String(20),
        nullable=False,
        default="OFF_DUTY",
        server_default="OFF_DUTY",
    )

    accepted_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, nullable=False, default=utc_now)
    updated_at = Column(
        DateTime, nullable=False,
        default=utc_now, onupdate=utc_now,
    )

    __table_args__ = (
        UniqueConstraint(
            "hospital_id", "user_id",
            name="uq_hospital_driver",
        ),
    )


class AmbulanceDriverInvitation(Base):
    __tablename__ = "ambulance_driver_invitations"

    id = Column(Integer, primary_key=True, autoincrement=True)

    membership_id = Column(
        Integer,
        ForeignKey(
            "hospital_driver_memberships.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )

    status = Column(
        String(20),
        nullable=False,
        default="PENDING",
        server_default="PENDING",
    )

    expires_at = Column(DateTime, nullable=False)
    responded_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)

    __table_args__ = (
        Index("ix_driver_invitation_status", "status", "expires_at"),
    )


class AmbulanceDriverAssignment(Base):
    __tablename__ = "ambulance_driver_assignments"

    ambulance_id = Column(Integer, primary_key=True)

    hospital_id = Column(Integer, nullable=False, index=True)

    driver_user_id = Column(
        Integer,
        nullable=False,
        unique=True,
    )

    assigned_at = Column(DateTime, nullable=False, default=utc_now)

    __table_args__ = (
        ForeignKeyConstraint(
            ["ambulance_id", "hospital_id"],
            ["ambulances.id", "ambulances.hospital_id"],
            name="fk_assignment_ambulance_hospital",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "driver_user_id"],
            [
                "hospital_driver_memberships.hospital_id",
                "hospital_driver_memberships.user_id",
            ],
            name="fk_assignment_driver_membership",
            ondelete="RESTRICT",
        ),
    )
