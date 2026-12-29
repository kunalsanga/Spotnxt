import uuid
import os
import asyncio
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from pydantic import ValidationError

from db.session import get_db
from models.user import User
from models.brand_profile import BrandProfile
from schemas.brand_profile import BrandProfileCreate, BrandProfileUpdate, BrandProfileResponse
from api.routes.auth import get_current_user
from services.external_storage import _upload_sync, S3_BUCKET_NAME, AWS_REGION, _guess_content_type, generate_presigned_url

router = APIRouter()

MAX_BRANDS_PER_USER = 50

@router.get("", response_model=List[BrandProfileResponse])
def get_brand_profiles(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Retrieve all brand profiles for the authenticated user."""
    brands = db.query(BrandProfile).filter(BrandProfile.user_id == current_user.id).order_by(BrandProfile.created_at.desc()).all()
    
    # Map to schema with calculated fields
    response_list = []
    for brand in brands:
        # Pydantic will map correctly if we convert it via from_orm or manually construct.
        # Here we manually construct to handle specific spec mappings like 'initial', 'fonts'.
        response_list.append(BrandProfileResponse(
            id=brand.id,
            name=brand.name,
            initial=brand.name[0].upper() if brand.name else "",
            logoUrl=generate_presigned_url(brand.logo_url) if brand.logo_url else None,
            description=brand.description,
            fonts=f"{brand.primary_font} / {brand.secondary_font}",
            colors=brand.colors,
            adjectives=brand.adjectives,
            marketPositioning=brand.market_positioning,
            contactInfo=brand.contact_info,
            campaigns=0,
            createdAt=brand.created_at
        ))
    return response_list

@router.get("/usage")
def get_brand_usage(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get the brand profile usage count vs limit."""
    used = db.query(BrandProfile).filter(BrandProfile.user_id == current_user.id).count()
    return {
        "used": used,
        "limit": MAX_BRANDS_PER_USER,
        "tier": "Agency Premium" if current_user.is_premium else "Standard",
        "isWorkspaceLimitReached": used >= MAX_BRANDS_PER_USER
    }

@router.post("", response_model=BrandProfileResponse, status_code=status.HTTP_201_CREATED)
def create_brand_profile(
    payload: BrandProfileCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new brand profile."""
    # Enforce limit
    used = db.query(BrandProfile).filter(BrandProfile.user_id == current_user.id).count()
    if used >= MAX_BRANDS_PER_USER:
        raise HTTPException(status_code=403, detail="USAGE_LIMIT_EXCEEDED")
        
    try:
        new_brand = BrandProfile(
            user_id=current_user.id,
            name=payload.name,
            description=payload.description,
            logo_url=payload.logo_url.split("?")[0] if payload.logo_url else None,
            primary_font=payload.primary_font,
            secondary_font=payload.secondary_font,
            colors=payload.colors,
            adjectives=payload.adjectives,
            market_positioning=payload.market_positioning,
            contact_info=payload.contact_info
        )
        db.add(new_brand)
        db.commit()
        db.refresh(new_brand)
        
        return BrandProfileResponse(
            id=new_brand.id,
            name=new_brand.name,
            initial=new_brand.name[0].upper() if new_brand.name else "",
            logoUrl=generate_presigned_url(new_brand.logo_url) if new_brand.logo_url else None,
            description=new_brand.description,
            fonts=f"{new_brand.primary_font} / {new_brand.secondary_font}",
            colors=new_brand.colors,
            adjectives=new_brand.adjectives,
            marketPositioning=new_brand.market_positioning,
            contactInfo=new_brand.contact_info,
            campaigns=0,
            createdAt=new_brand.created_at
        )
    except SQLAlchemyError as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))

@router.put("/{brand_id}", response_model=BrandProfileResponse)
def update_brand_profile(
    brand_id: str,
    payload: BrandProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update an existing brand profile."""
    brand = db.query(BrandProfile).filter(BrandProfile.id == brand_id, BrandProfile.user_id == current_user.id).first()
    if not brand:
        raise HTTPException(status_code=404, detail="BRAND_NOT_FOUND")
        
    brand.name = payload.name
    brand.description = payload.description
    brand.logo_url = payload.logo_url.split("?")[0] if payload.logo_url else None
    brand.primary_font = payload.primary_font
    brand.secondary_font = payload.secondary_font
    brand.colors = payload.colors
    brand.adjectives = payload.adjectives
    brand.market_positioning = payload.market_positioning
    brand.contact_info = payload.contact_info
    
    db.commit()
    db.refresh(brand)
    
    return BrandProfileResponse(
        id=brand.id,
        name=brand.name,
        initial=brand.name[0].upper() if brand.name else "",
        logoUrl=generate_presigned_url(brand.logo_url) if brand.logo_url else None,
        description=brand.description,
        fonts=f"{brand.primary_font} / {brand.secondary_font}",
        colors=brand.colors,
        adjectives=brand.adjectives,
        marketPositioning=brand.market_positioning,
        contactInfo=brand.contact_info,
        campaigns=0,
        createdAt=brand.created_at
    )

@router.delete("/{brand_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_brand_profile(
    brand_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a brand profile."""
    brand = db.query(BrandProfile).filter(BrandProfile.id == brand_id, BrandProfile.user_id == current_user.id).first()
    if not brand:
        raise HTTPException(status_code=404, detail="BRAND_NOT_FOUND")
        
    db.delete(brand)
    db.commit()
    return None

@router.post("/logo/upload")
async def upload_brand_logo(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user)
):
    """Upload a logo to S3."""
    # Validate MIME Type
    allowed_types = ["image/png", "image/jpeg", "image/svg+xml"]
    if file.content_type not in allowed_types:
        raise HTTPException(status_code=400, detail="INVALID_FILE_TYPE")
        
    # Read file content and validate size
    content = await file.read()
    if len(content) > 2 * 1024 * 1024:  # 2MB
        raise HTTPException(status_code=400, detail="FILE_TOO_LARGE")
        
    # S3 Upload logic
    ext = os.path.splitext(file.filename)[1] if file.filename else ".png"
    file_name = f"brand_{uuid.uuid4().hex[:8]}{ext}"
    s3_key = f"logos/{file_name}"
    
    try:
        await asyncio.to_thread(_upload_sync, content, s3_key, "public-read")
        final_url = f"https://{S3_BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{s3_key}"
        presigned_url = generate_presigned_url(final_url)
        return {"logoUrl": presigned_url}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Upload failed")
