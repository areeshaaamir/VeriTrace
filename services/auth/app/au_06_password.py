from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
import bcrypt

from .database import get_db
from .models import User
from .schemas import PasswordUpdateRequest
from .au_04_rbac import get_current_user

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.put("/password", status_code=status.HTTP_200_OK)
def update_password(
    payload: PasswordUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    VF-14 [AU-06]: Verify current password, re-hash new password,
    and invalidate all prior active JWT tokens.
    """
    is_valid = bcrypt.checkpw(
        payload.current_password.encode("utf-8"),
        current_user.hashed_password.encode("utf-8"),
    )
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    new_hash = bcrypt.hashpw(
        payload.new_password.encode("utf-8"),
        bcrypt.gensalt(),
    ).decode("utf-8")

    current_user.hashed_password = new_hash
    current_user.token_version += 1  # Invalidate all prior active tokens
    db.commit()
    db.refresh(current_user)

    return {"message": "Password updated successfully. Please log in again."}

