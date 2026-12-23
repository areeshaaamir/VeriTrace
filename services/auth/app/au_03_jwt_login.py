import os
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from .models import User
from .schemas import LoginRequest, TokenResponse
from .au_01_registration import verify_password

SECRET_KEY = os.getenv("JWT_SECRET_KEY", "veritrace-dev-secret-change-in-prod")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "60"))


def create_access_token(user: User) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    # VF-12: Encode user's RBAC role inside JWT payload
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "exp": expire,
        "ver": user.token_version,
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def authenticate_user(db: Session, credentials: LoginRequest) -> TokenResponse:
    normalized_email = credentials.email.lower().strip()
    user = db.query(User).filter(User.email == normalized_email).first()

    # VF-11: Non-revealing error alert for invalid credentials
    if not user or not verify_password(credentials.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token(user)
    return TokenResponse(access_token=token, role=user.role)

