from fastapi.testclient import TestClient
from sqlmodel import Session
from datetime import datetime, timezone
import csv
from io import StringIO

from main import app
from core.database import engine
from models.prospect import SocialProfile, Post, ProspectAnalysis
from sqlmodel import SQLModel

def setup_db():
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)

client = TestClient(app)

def seed_db():
    setup_db()
    with Session(engine) as session:
        # User 1: High Score (Analyzed)
        profile1 = SocialProfile(
            platform_user_id="user1", username="high_intent", name="User One",
            followers=1000
        )
        post1 = Post(
            platform_post_id="post1", text="Meta ROAS is down, help!", 
            posted_at=datetime.now(timezone.utc), profile=profile1
        )
        
        # User 2: Low Score (Analyzed)
        profile2 = SocialProfile(
            platform_user_id="user2", username="low_intent", name="User Two",
            followers=100
        )
        post2 = Post(
            platform_post_id="post2", text="Ads are slightly annoying today", 
            posted_at=datetime.now(timezone.utc), profile=profile2
        )
        
        # User 3: Unanalyzed
        profile3 = SocialProfile(
            platform_user_id="user3", username="unanalyzed", name="User Three",
            followers=500
        )
        post3 = Post(
            platform_post_id="post3", text="I like marketing", 
            posted_at=datetime.now(timezone.utc), profile=profile3
        )
        
        session.add_all([profile1, post1, profile2, post2, profile3, post3])
        session.commit()
        session.refresh(profile1)
        session.refresh(profile2)
        
        analysis1 = ProspectAnalysis(
            post=post1, profile_id=profile1.id,
            pain_category="ROAS Decline", pain_evidence="ROAS is down",
            intent_level="HIGH", company_fit="HIGH", spotnxt_fit="HIGH",
            total_score=95, reasoning="Clear pain and intent",
            score_breakdown="{}"
        )
        
        analysis2 = ProspectAnalysis(
            post=post2, profile_id=profile2.id,
            pain_category="None", pain_evidence="None",
            intent_level="LOW", company_fit="LOW", spotnxt_fit="LOW",
            total_score=20, reasoning="No real intent",
            score_breakdown="{}"
        )
        
        session.add_all([analysis1, analysis2])
        session.commit()


def test_get_analyzed_prospects():
    seed_db()
    response = client.get("/api/prospects?status=analyzed")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    # Should be sorted by score descending
    assert data[0]["analysis"]["total_score"] == 95
    assert data[1]["analysis"]["total_score"] == 20
    
    assert data[0]["analysis"]["pain_evidence"] == "ROAS is down"
    assert data[0]["analysis"]["company_fit"] == "HIGH"
    assert data[0]["analysis"]["spotnxt_fit"] == "HIGH"

def test_get_unanalyzed_prospects():
    seed_db()
    response = client.get("/api/prospects?status=unanalyzed")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["profile"]["username"] == "unanalyzed"
    assert data[0]["analysis"] is None

def test_get_all_prospects():
    seed_db()
    response = client.get("/api/prospects?status=all")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 3

def test_filtering():
    seed_db()
    response = client.get("/api/prospects?status=analyzed&min_score=50")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["analysis"]["total_score"] == 95
    
    response = client.get("/api/prospects?status=analyzed&intent_level=HIGH")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["profile"]["username"] == "high_intent"

def test_csv_export():
    seed_db()
    response = client.get("/api/prospects/csv?status=analyzed")
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    
    content = response.content.decode('utf-8')
    csv_reader = csv.reader(StringIO(content))
    rows = list(csv_reader)
    
    assert len(rows) == 3 # Header + 2 data rows
    assert rows[0][0] == "Source"
    assert rows[0][1] == "Score"
    # Pain Evidence is at index 17 in the new expanded CSV format (Source column added)
    assert rows[0][17] == "Pain Evidence"
    
    # Check top row - Source, Score, Username, Name, Profile URL, Followers, Bio, Website, Location, Post Text, Post URL, Posted At, Likes, Replies, Reposts, Views, Pain Category, Pain Evidence
    assert rows[1][0] == "X"
    assert rows[1][1] == "95"
    assert rows[1][2] == "high_intent"
    assert rows[1][17] == "ROAS is down"

if __name__ == "__main__":
    test_get_analyzed_prospects()
    test_get_unanalyzed_prospects()
    test_get_all_prospects()
    test_filtering()
    test_csv_export()
    print("ALL API VALIDATIONS PASSED.")
