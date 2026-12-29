from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List, Optional
from db.session import get_async_db
from models.user import User
from models.meta.campaign import MetaCampaign
from models.partner import Partner
from models.admin import AdminUser
from services.auth import get_current_admin_user_async
from pydantic import BaseModel

router = APIRouter(prefix="/admin", tags=["Admin Search"])

# --- Schemas ---
class SearchResult(BaseModel):
    type: str # 'user', 'campaign', 'partner'
    id: int
    title: str
    subtitle: Optional[str] = None
    link: str

# --- Routes ---

@router.get("/search", response_model=List[SearchResult])
async def global_search(
    q: str,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Search across Users, Campaigns, and Partners.
    """
    results = []
    
    # 1. Search Users
    stmt_users = select(User).where(User.email.ilike(f"%{q}%") | User.full_name.ilike(f"%{q}%")).limit(5)
    users = (await db.execute(stmt_users)).scalars().all()
    for u in users:
        results.append({
            "type": "user",
            "id": u.id,
            "title": u.full_name or u.email,
            "subtitle": u.email,
            "link": f"/admin/clients/{u.id}"
        })
        
    # 2. Search Campaigns
    stmt_campaigns = select(MetaCampaign).where(MetaCampaign.name.ilike(f"%{q}%")).limit(5)
    campaigns = (await db.execute(stmt_campaigns)).scalars().all()
    for c in campaigns:
        results.append({
            "type": "campaign",
            "id": c.id,
            "title": c.name,
            "subtitle": c.status,
            "link": f"/admin/campaigns/{c.id}"
        })
        
    # 3. Search Partners
    stmt_partners = select(Partner).where(Partner.name.ilike(f"%{q}%") | Partner.email.ilike(f"%{q}%")).limit(5)
    partners = (await db.execute(stmt_partners)).scalars().all()
    for p in partners:
        results.append({
            "type": "partner",
            "id": p.id,
            "title": p.name,
            "subtitle": p.email,
            "link": f"/admin/partners/{p.id}"
        })
        
    return results
