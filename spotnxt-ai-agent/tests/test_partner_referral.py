import json
from fastapi.testclient import TestClient
from main import app
from db.session import SessionLocal
from models.partner import Partner, PartnerStatus

def test_partner_referral_redirect():
    db = SessionLocal()
    try:
        # Check if already exists to avoid unique violations
        test_partner = db.query(Partner).filter(Partner.email == "testpartner@example.com").first()
        if not test_partner:
            test_partner = Partner(
                name="Test Partner",
                email="testpartner@example.com",
                hashed_password="dummy",
                referral_code="PTR-TEST-123",
                status=PartnerStatus.ACTIVE,
                is_active=True
            )
            db.add(test_partner)
            db.commit()
            db.refresh(test_partner)

        client = TestClient(app)
        
        # Call the redirect route with follow_redirects=False to inspect the headers
        response = client.get("/api/auth/partner/refer?code=PTR-TEST-123", follow_redirects=False)
        
        # Assert redirect
        assert response.status_code in [302, 307]
        assert "sign-in" in response.headers["location"]
        
        # Assert cookie is set correctly
        assert "utm_data" in response.cookies
        cookie_val = response.cookies["utm_data"]
        if cookie_val.startswith('"') and cookie_val.endswith('"'):
            # TestClient/requests might return the raw quoted cookie value
            cookie_data = json.loads(json.loads(cookie_val))
        else:
            cookie_data = json.loads(cookie_val)
        assert cookie_data["partner"] == "PTR-TEST-123"
        
        # Clean up
        db.delete(test_partner)
        db.commit()
    finally:
        db.close()
