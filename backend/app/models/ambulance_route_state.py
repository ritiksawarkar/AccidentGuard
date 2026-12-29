from sqlalchemy import (
    Column,
    Integer,
    BigInteger,
    String,
    Float,
    DateTime,
    ForeignKey,
    Index,
)

from app.database import Base
from app.models.ambulance import utc_now


class AmbulanceRouteState(Base):

    __tablename__ = "ambulance_route_states"

    dispatch_id = Column(
        Integer,
        ForeignKey(
            "ambulance_dispatches.id",
            ondelete="RESTRICT",
        ),
        primary_key=True,
    )

    leg = Column(
        String(30),
        primary_key=True,
    )

    route_id = Column(
        Integer,
        ForeignKey(
            "ambulance_routes.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    tracking_session_id = Column(
        String(36),
        nullable=True,
    )

    last_sequence = Column(
        BigInteger,
        nullable=False,
        default=0,
        server_default="0",
    )

    last_captured_at = Column(
        DateTime,
        nullable=True,
    )

    consecutive_deviations = Column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    previous_travelled_m = Column(
        Float(precision=53),
        nullable=True,
    )

    last_attempt_at = Column(
        DateTime,
        nullable=True,
    )

    lease_token = Column(
        String(36),
        nullable=True,
    )

    lease_expires_at = Column(
        DateTime,
        nullable=True,
    )

    last_result = Column(
        String(80),
        nullable=True,
    )

    updated_at = Column(
        DateTime,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    __table_args__ = (

        Index(
            "ix_route_state_lease_expiry",
            "lease_expires_at",
        ),

        Index(
            "ix_route_state_updated",
            "updated_at",
        ),
    )
