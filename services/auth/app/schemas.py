import re
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, EmailStr, Field, field_validator

ValidRole = Literal["citizen", "journalist", "osint_analyst", "editor", "admin"]


class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    privacy_accepted: bool
    role: ValidRole = "citizen"

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if not re.search(r"[A-Z]", v):
            raise ValueError("Password must contain at least one uppercase letter.")
        if not re.search(r"[a-z]", v):
            raise ValueError("Password must contain at least one lowercase letter.")
        if not re.search(r"\d", v):
            raise ValueError("Password must contain at least one digit.")
        if not re.search(r"[!@#$%^&*(),.?\":{}|<>_\-]", v):
            raise ValueError("Password must contain at least one special character.")
        return v

    @field_validator("privacy_accepted")
    @classmethod
    def validate_privacy_consent(cls, v: bool) -> bool:
        if not v:
            raise ValueError("Explicit Privacy Notice consent is required to register.")
        return v


class UserResponse(BaseModel):
    id: int
    name: str
    email: EmailStr
    role: ValidRole
    privacy_accepted: bool
    consent_timestamp: datetime

    model_config = {"from_attributes": True}


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: ValidRole


class RoleAssignRequest(BaseModel):
    role: ValidRole

 # VF-14 [AU-06]: Password update request schema
class PasswordUpdateRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8)

# VF-15 [AU-07]: Account deletion confirmation schema
class DeleteAccountRequest(BaseModel):
    password: str
    

