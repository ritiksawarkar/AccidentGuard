from sqlalchemy import Column, Integer, Float, String, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime
from app.database import Base

class Accident(Base):
    __tablename__ = "accidents"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    vehicle_id = Column(Integer, ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False, index=True)
    request_id = Column(String(36), nullable=True, unique=True)
    request_digest = Column(String(64), nullable=True)
    location_source = Column(String(12), nullable=True)
    event_type = Column(String(32), nullable=True)
    reported_cause = Column(String(32), nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    date_str = Column(String(30), nullable=False)
    time_str = Column(String(30), nullable=False)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    impact_g = Column(Float, nullable=True)
    status = Column(String(50), nullable=False, default="pending")
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)

    # Relationships
    vehicle = relationship("Vehicle", back_populates="accidents")
    notifications = relationship("Notification", back_populates="accident", cascade="all, delete-orphan")
