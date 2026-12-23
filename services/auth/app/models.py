from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, DateTime, Boolean
from .database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    # VF-12 RBAC roles: citizen, journalist, osint_analyst, editor, admin
    role = Column(String(50), nullable=False, default="citizen")
    # VF-10 Privacy Notice consent tracking
    privacy_accepted = Column(Boolean, nullable=False, default=False)
    consent_timestamp = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    token_version = Column(Integer, default=1, nullable=False)
    

    