from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
import bcrypt

from .database import get_db
from .models import User
from .schemas import DeleteAccountRequest
from .au_04_rbac import get_current_user

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.delete("/account", status_code=status.HTTP_200_OK)
def delete_account(
    payload: DeleteAccountRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    VF-15 [AU-07]: Verify explicit password confirmation before permanently
    deleting the user account and personal data.
    """
    is_valid = bcrypt.checkpw(
        payload.password.encode("utf-8"),
        current_user.hashed_password.encode("utf-8"),
    )
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password confirmation failed.",
        )

    db.delete(current_user)
    db.commit()
    return {"message": "Account permanently deleted."}

