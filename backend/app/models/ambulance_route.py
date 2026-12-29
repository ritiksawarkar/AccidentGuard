from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    DateTime,
    Text,
    JSON,
    ForeignKey,
    UniqueConstraint,
    Index,
)

from app.database import Base
from app.models.ambulance import utc_now


class AmbulanceRoute(Base):

    __tablename__ = "ambulance_routes"

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    dispatch_id = Column(
        Integer,
        ForeignKey(
            "ambulance_dispatches.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    leg = Column(
        String(30),
        nullable=False,
    )

    version = Column(
        Integer,
        nullable=False,
    )

    status = Column(
        String(20),
        nullable=False,
        default="ACTIVE",
        server_default="ACTIVE",
    )

    provider = Column(
        String(30),
        nullable=False,
        default="ORS",
        server_default="ORS",
    )

    profile = Column(
        String(40),
        nullable=False,
        default="driving-car",
        server_default="driving-car",
    )

    origin_latitude = Column(
        Float(precision=53),
        nullable=False,
    )

    origin_longitude = Column(
        Float(precision=53),
        nullable=False,
    )

    destination_latitude = Column(
        Float(precision=53),
        nullable=False,
    )

    destination_longitude = Column(
        Float(precision=53),
        nullable=False,
    )

    distance_m = Column(
        Float(precision=53),
        nullable=False,
    )

    duration_seconds = Column(
        Float(precision=53),
        nullable=False,
    )

    geometry = Column(
        JSON,
        nullable=False,
    )

    navigation_steps = Column(
        JSON,
        nullable=True,
    )

    origin_gps_sequence = Column(
        String(30),
        nullable=True,
    )

    origin_tracking_session_id = Column(
        String(36),
        nullable=True,
    )

    reroute_reason = Column(
        String(50),
        nullable=False,
        default="INITIAL_ROUTE",
    )

    previous_route_id = Column(
        Integer,
        ForeignKey(
            "ambulance_routes.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    created_at = Column(
        DateTime,
        nullable=False,
        default=utc_now,
    )

    superseded_at = Column(
        DateTime,
        nullable=True,
    )

    expires_at = Column(
        DateTime,
        nullable=True,
    )

    provider_metadata = Column(
        JSON,
        nullable=True,
    )

    error_message = Column(
        Text,
        nullable=True,
    )

    __table_args__ = (

        UniqueConstraint(
            "dispatch_id",
            "leg",
            "version",
            name="uq_ambulance_route_version",
        ),

        Index(
            "ix_ambulance_route_current",
            "dispatch_id",
            "leg",
            "status",
            "version",
        ),

        Index(
            "ix_ambulance_route_created",
            "created_at",
        ),

        Index(
            "ix_ambulance_route_expires",
            "expires_at",
        ),
    )
