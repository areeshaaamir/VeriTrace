from datetime import datetime, timezone
from fastapi import HTTPException, status
from passlib.context import CryptContext
from sqlalchemy.orm import Session
from .models import User
from .schemas import RegisterRequest

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(plain_password: str) -> str:
    return pwd_context.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def register_new_user(db: Session, payload: RegisterRequest) -> User:
    normalized_email = payload.email.lower().strip()

    # VF-9: Duplicate email rejection with clear message
    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    # VF-10: Explicit consent check and UTC timestamp recording
    if not payload.privacy_accepted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Privacy Notice must be accepted before registration.",
        )

    new_user = User(
        name=payload.name.strip(),
        email=normalized_email,
        hashed_password=hash_password(payload.password),
        role=payload.role,
        privacy_accepted=True,
        consent_timestamp=datetime.now(timezone.utc),
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user

