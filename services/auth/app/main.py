from fastapi import FastAPI, Depends, status
from sqlalchemy.orm import Session
from .database import Base, engine, get_db
from .schemas import RegisterRequest, UserResponse, LoginRequest, TokenResponse, RoleAssignRequest
from .au_01_registration import register_new_user
from .au_03_jwt_login import authenticate_user
from .au_04_rbac import require_roles, provision_user_role, get_current_token_payload
from .au_05_logout import router as logout_router
from .au_06_password import router as password_router
from .au_07_delete_account import router as delete_account_router
from .au_08_admin_rbac import router as admin_rbac_router 

Base.metadata.create_all(bind=engine)

app = FastAPI(title="VeriTrace Auth & RBAC Service", version="1.0.0")
app.include_router(password_router) 
app.include_router(delete_account_router) 
app.include_router(admin_rbac_router) 
app.include_router(logout_router) 


@app.post("/auth/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    return register_new_user(db, payload)


@app.post("/auth/login", response_model=TokenResponse)
def login(credentials: LoginRequest, db: Session = Depends(get_db)):
    return authenticate_user(db, credentials)


@app.get("/auth/me")
def get_me(payload: dict = Depends(get_current_token_payload)):
    return {"user_id": payload["sub"], "email": payload["email"], "role": payload["role"]}


@app.patch("/auth/users/{user_id}/role", response_model=UserResponse)
def assign_role(
    user_id: int,
    body: RoleAssignRequest,
    db: Session = Depends(get_db),
    _: dict = Depends(require_roles(["admin"])),
):
    return provision_user_role(db, user_id, body.role)


@app.get("/forensics/pro-workspace")
def pro_forensic_view(
    payload: dict = Depends(require_roles(["journalist", "osint_analyst", "editor", "admin"])),
):
    return {
        "message": "Welcome to VeriTrace Professional Forensic Workspace.",
        "role": payload["role"],
    }

from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Demo ke liye sab allow
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
