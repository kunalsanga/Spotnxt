import sys
import os
from sqlalchemy import create_engine

# Add project root to path
sys.path.append(os.getcwd())

from db.base import Base
from config import settings
# Import all models to ensure they are registered with Base
import models.user
import models.admin
import models.partner
import models.meta.campaign
import models.meta.ad_accounts
import models.meta.ad_set
import models.meta.ads
import models.subscription
import models.logs.activity
import models.meta.async_job
import models.brand_profile

def init_db():
    database_url = settings.SYNC_DATABASE_URL
    if not database_url:
        print("Error: SYNC_DATABASE_URL not found.")
        return

    engine = create_engine(database_url)
    
    print("Creating all tables...")
    Base.metadata.create_all(bind=engine)
    print("Tables created successfully.")

if __name__ == "__main__":
    init_db()
