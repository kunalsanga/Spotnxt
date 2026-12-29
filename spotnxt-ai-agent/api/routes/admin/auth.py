from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from db.session import get_db
from models.admin import AdminUser, AdminRole
from schemas.admin.auth import AdminLogin, AdminInvite, AdminTokenResponse, AdminResponse
from utils.security import verify_password, get_password_hash
from services.auth import create_access_token, get_current_admin_user

router = APIRouter()

@router.post("/admin/auth/login", response_model=AdminTokenResponse)
def admin_login(payload: AdminLogin, db: Session = Depends(get_db)):
    """
    Isolated Admin Login.
    Checks 'admin_users' table only.
    """
    admin = db.query(AdminUser).filter(AdminUser.email == payload.email).first()
    
    if not admin:
        raise HTTPException(status_code=401, detail="Invalid credentials")
        
    if not verify_password(payload.password, admin.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")
        
    if not admin.is_active:
        raise HTTPException(status_code=403, detail="Admin account is inactive")
        
    # Generate Token with 'web_admin' scope or similar to distinguish from client users if needed
    # For now, standard token but user_id refers to admin_id. 
    # To differentiate, we might want to add 'is_admin_user': True to token payload or use subject 'admin:{id}'
    # But sticking to simple user_id for now, assuming auth middleware checks table based on route or logic.
    # actually, `get_current_user` in auth.py checks `User` table.
    # We need `get_current_admin_user` to check `AdminUser` table.
    
    # Let's add a custom claim 'type': 'admin'
    access_token = create_access_token(user_id=admin.id, additional_claims={"type": "admin", "role": admin.role.value})
    
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "admin": admin
    }

@router.post("/admin/auth/invite", response_model=AdminResponse)
def invite_admin(
    payload: AdminInvite, 
    db: Session = Depends(get_db),
    current_admin: AdminUser = Depends(get_current_admin_user) # We need to update this dependency
):
    """
    Super Admin can invite new admins.
    """
    if current_admin.role != AdminRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admins can invite new admins.")
        
    existing = db.query(AdminUser).filter(AdminUser.email == payload.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Admin with this email already exists")
        
    # Generate temp password or handle invite flow. For now, setting a default or random?
    # Requirement says "Invite" button. Usually sends email.
    # For simplicity, we'll set a default password "ChangeMe123!" and expect email logic later.
    default_password = "ChangeMe123!" 
    
    new_admin = AdminUser(
        email=payload.email,
        full_name=payload.fullName,
        role=payload.role,
        hashed_password=get_password_hash(default_password),
        is_active=True
    )
    
    db.add(new_admin)
    db.commit()
    db.refresh(new_admin)
    
    return new_admin
