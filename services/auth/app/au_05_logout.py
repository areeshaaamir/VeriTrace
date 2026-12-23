from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from .database import get_db
from .models import User
from .au_04_rbac import get_current_user

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/logout", status_code=status.HTTP_200_OK)
def logout_user(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    VF-13 [AU-05]: Invalidate all active JWT tokens for the user
    by incrementing token_version.
    """
    current_user.token_version += 1
    db.commit()
    db.refresh(current_user)
    return {"message": "Logged out successfully. Active tokens invalidated."}
