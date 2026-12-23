from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from .database import get_db
from .models import User
from .schemas import RoleAssignRequest
from .au_04_rbac import require_roles

router = APIRouter(prefix="/auth/admin", tags=["Admin RBAC"])


@router.get("/users", status_code=status.HTTP_200_OK)
def list_users_for_admin(
    _: dict = Depends(require_roles(["admin"])),
    db: Session = Depends(get_db),
):
    """
    VF-16 [AU-08]: Admin endpoint to list registered users with their
    current RBAC roles and account status.
    """
    users = db.query(User).all()
    return [
        {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "is_active": getattr(user, "is_active", True),
        }
        for user in users
    ]


@router.put("/users/{user_id}/role", status_code=status.HTTP_200_OK)
def update_user_role(
    user_id: int,
    payload: RoleAssignRequest,
    _: dict = Depends(require_roles(["admin"])),
    db: Session = Depends(get_db),
):
    """
    VF-16 [AU-08]: Update a user's RBAC role. Takes effect on subsequent
    token issuance.
    """
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    user.role = payload.role
    db.commit()
    db.refresh(user)

    return {
        "message": "User role updated successfully.",
        "user": {
            "id": user.id,
            "email": user.email,
            "role": user.role,
        },
    }
