from sqlalchemy import (
    Column,
    Integer,
    BigInteger,
    String,
    DateTime,
    Float,
    Boolean,
    ForeignKey,
    Index,
    UniqueConstraint,
)

from app.database import Base
from app.models.ambulance import utc_now


class AmbulanceLatestLocation(Base):

    __tablename__ = "ambulance_latest_locations"

    ambulance_id = Column(
        Integer,
        ForeignKey("ambulances.id", ondelete="RESTRICT"),
        primary_key=True,
    )

    driver_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    dispatch_id = Column(
        Integer,
        ForeignKey(
            "ambulance_dispatches.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
        index=True,
    )

    tracking_session_id = Column(
        String(36), nullable=False
    )

    sequence_number = Column(
        BigInteger, nullable=False
    )

    latitude = Column(Float(precision=53), nullable=False)
    longitude = Column(Float(precision=53), nullable=False)

    accuracy_m = Column(Float, nullable=False)

    speed_mps = Column(Float, nullable=True)
    bearing_deg = Column(Float, nullable=True)
    altitude_m = Column(Float, nullable=True)

    is_mock = Column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
    )

    captured_at = Column(
        DateTime, nullable=False
    )

    received_at = Column(
        DateTime,
        nullable=False,
        default=utc_now,
    )

    assignment_started_at = Column(
        DateTime, nullable=False
    )

    __table_args__ = (
        Index(
            "ix_ambulance_latest_received",
            "received_at",
        ),
    )


class AmbulanceLocation(Base):

    __tablename__ = "ambulance_locations"

    id = Column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
    )

    ambulance_id = Column(
        Integer,
        ForeignKey("ambulances.id", ondelete="RESTRICT"),
        nullable=False,
    )

    driver_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    dispatch_id = Column(
        Integer,
        ForeignKey(
            "ambulance_dispatches.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    tracking_session_id = Column(
        String(36), nullable=False
    )

    sequence_number = Column(
        BigInteger, nullable=False
    )

    latitude = Column(Float(precision=53), nullable=False)
    longitude = Column(Float(precision=53), nullable=False)

    accuracy_m = Column(Float, nullable=False)

    speed_mps = Column(Float, nullable=True)
    bearing_deg = Column(Float, nullable=True)
    altitude_m = Column(Float, nullable=True)

    captured_at = Column(
        DateTime, nullable=False
    )

    received_at = Column(
        DateTime,
        nullable=False,
        default=utc_now,
    )

    __table_args__ = (

        UniqueConstraint(
            "ambulance_id",
            "tracking_session_id",
            "sequence_number",
            name="uq_ambulance_location_sample",
        ),

        Index(
            "ix_ambulance_location_time",
            "ambulance_id",
            "captured_at",
        ),

        Index(
            "ix_dispatch_location_time",
            "dispatch_id",
            "captured_at",
        ),

        Index(
            "ix_location_received_at",
            "received_at",
        ),
    )
