from typing import Optional
import json
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlmodel import Session, select
import csv
from io import StringIO
from datetime import datetime

from core.database import engine
from models.prospect import Post, SocialProfile, ProspectAnalysis

router = APIRouter(prefix="/api/prospects", tags=["Prospects"])

def get_session():
    with Session(engine) as session:
        yield session

def build_prospect_query(
    min_score: Optional[int] = None,
    intent_level: Optional[str] = None,
    pain_category: Optional[str] = None,
    spotnxt_fit: Optional[str] = None,
    source: Optional[str] = None,
    status: Optional[str] = Query("analyzed", description="'analyzed', 'unanalyzed', or 'all'")
):
    query = select(Post)
    
    if status == "analyzed":
        query = query.join(ProspectAnalysis)
    elif status == "unanalyzed":
        query = query.outerjoin(ProspectAnalysis).where(ProspectAnalysis.id == None)
    else: # "all"
        query = query.outerjoin(ProspectAnalysis)
        
    if min_score is not None:
        query = query.where(ProspectAnalysis.total_score >= min_score)
    if intent_level is not None:
        query = query.where(ProspectAnalysis.intent_level == intent_level)
    if pain_category is not None:
        query = query.where(ProspectAnalysis.pain_category == pain_category)
    if spotnxt_fit is not None:
        query = query.where(ProspectAnalysis.spotnxt_fit == spotnxt_fit)
    if source is not None and source in ("x", "reddit"):
        query = query.where(Post.source == source)
        
    # Sort by total_score desc (unanalyzed posts will have null analysis, which is usually last)
    query = query.order_by(ProspectAnalysis.total_score.desc())
    return query

def format_prospect_json(post: Post):
    profile = post.profile
    analysis = post.analysis
    source = getattr(post, 'source', 'x') or 'x'
    
    # Parse metrics from JSON string
    try:
        metrics = json.loads(post.metrics_json) if post.metrics_json else {}
    except (json.JSONDecodeError, TypeError):
        metrics = {}
    
    # Build profile URL based on source
    if source == "reddit":
        profile_url = f"https://reddit.com/user/{profile.username}"
    else:
        profile_url = f"https://x.com/{profile.username}"
    
    return {
        "source": source,
        "profile": {
            "username": profile.username,
            "name": profile.name,
            "followers": profile.followers,
            "website": profile.website,
            "bio": profile.bio,
            "location": profile.location,
            "profile_url": profile_url
        },
        "post": {
            "id": post.platform_post_id,
            "text": post.text,
            "url": post.url,
            "posted_at": post.posted_at.isoformat() if post.posted_at else None,
            "likes": metrics.get("likes", metrics.get("upvotes", 0)),
            "replies": metrics.get("replies", metrics.get("num_comments", 0)),
            "reposts": metrics.get("reposts", 0),
            "views": metrics.get("views", 0),
            "subreddit": metrics.get("subreddit", None),
        },
        "analysis": {
            "total_score": analysis.total_score,
            "pain_category": analysis.pain_category,
            "pain_evidence": analysis.pain_evidence,
            "intent_level": analysis.intent_level,
            "company_fit": analysis.company_fit,
            "spotnxt_fit": analysis.spotnxt_fit,
            "reasoning": analysis.reasoning,
            "score_breakdown": analysis.score_breakdown,
            "disqualification_reason": analysis.disqualification_reason,
            "analyzed_at": analysis.analyzed_at.isoformat() if analysis.analyzed_at else None
        } if analysis else None
    }


@router.get("")
def get_prospects(
    min_score: Optional[int] = None,
    intent_level: Optional[str] = None,
    pain_category: Optional[str] = None,
    spotnxt_fit: Optional[str] = None,
    source: Optional[str] = Query(None, description="Filter by source: 'x' or 'reddit'"),
    status: Optional[str] = Query("analyzed", description="'analyzed', 'unanalyzed', or 'all'"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    session: Session = Depends(get_session)
):
    query = build_prospect_query(min_score, intent_level, pain_category, spotnxt_fit, source, status)
    query = query.offset(skip).limit(limit)
    
    posts = session.exec(query).all()
    
    return [format_prospect_json(post) for post in posts]

@router.get("/csv")
def get_prospects_csv(
    min_score: Optional[int] = None,
    intent_level: Optional[str] = None,
    pain_category: Optional[str] = None,
    spotnxt_fit: Optional[str] = None,
    source: Optional[str] = Query(None, description="Filter by source: 'x' or 'reddit'"),
    status: Optional[str] = Query("analyzed", description="'analyzed', 'unanalyzed', or 'all'"),
    session: Session = Depends(get_session)
):
    query = build_prospect_query(min_score, intent_level, pain_category, spotnxt_fit, source, status)
    query = query.limit(1000)
    
    posts = session.exec(query).all()
    
    output = StringIO()
    writer = csv.writer(output)
    
    # Write header with all useful fields
    writer.writerow([
        "Source", "Score", "Username", "Name", "Profile URL", "Followers", 
        "Bio", "Website", "Location",
        "Post Text", "Post URL", "Posted At", 
        "Likes", "Replies", "Reposts", "Views",
        "Pain Category", "Pain Evidence", "Intent Level", 
        "Company Fit", "Spotnxt Fit", "Score Breakdown",
        "Reasoning", "Disqualification Reason", "Analyzed At"
    ])
    
    for post in posts:
        profile = post.profile
        analysis = post.analysis
        post_source = getattr(post, 'source', 'x') or 'x'
        
        # Parse metrics
        try:
            metrics = json.loads(post.metrics_json) if post.metrics_json else {}
        except (json.JSONDecodeError, TypeError):
            metrics = {}
        
        if post_source == "reddit":
            profile_url = f"https://reddit.com/user/{profile.username}"
        else:
            profile_url = f"https://x.com/{profile.username}"
        
        row = [
            post_source.upper(),
            analysis.total_score if analysis else "",
            profile.username,
            profile.name or "",
            profile_url,
            profile.followers,
            profile.bio or "",
            profile.website or "",
            profile.location or "",
            post.text,
            post.url or "",
            post.posted_at.isoformat() if post.posted_at else "",
            metrics.get("likes", metrics.get("upvotes", "")),
            metrics.get("replies", metrics.get("num_comments", "")),
            metrics.get("reposts", ""),
            metrics.get("views", ""),
            analysis.pain_category if analysis else "",
            analysis.pain_evidence if analysis else "",
            analysis.intent_level if analysis else "",
            analysis.company_fit if analysis else "",
            analysis.spotnxt_fit if analysis else "",
            analysis.score_breakdown if analysis else "",
            analysis.reasoning if analysis else "",
            analysis.disqualification_reason if analysis else "",
            analysis.analyzed_at.isoformat() if analysis and analysis.analyzed_at else ""
        ]
        writer.writerow(row)
        
    output.seek(0)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"prospects_{timestamp}.csv"
    
    return StreamingResponse(
        output,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )
