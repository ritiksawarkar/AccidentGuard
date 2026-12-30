from sqlalchemy import BigInteger, Column, DateTime, Float, ForeignKey, Integer, String
from app.database import Base


class AmbulanceReliableLocation(Base):
    __tablename__ = "ambulance_reliable_locations"

    ambulance_id = Column(Integer, ForeignKey("ambulances.id", ondelete="CASCADE"), primary_key=True)
    driver_user_id = Column(Integer, nullable=False)
    dispatch_id = Column(Integer, nullable=True)
    tracking_session_id = Column(String(36), nullable=False)
    sequence_number = Column(BigInteger, nullable=False)
    assignment_started_at = Column(DateTime, nullable=False)
    latitude = Column(Float(53), nullable=False)
    longitude = Column(Float(53), nullable=False)
    accuracy_m = Column(Float(53), nullable=False)
    captured_at = Column(DateTime, nullable=False)
    received_at = Column(DateTime, nullable=False)
