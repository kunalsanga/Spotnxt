import os
from sqlalchemy import create_engine, text

DATABASE_URL = "postgresql+psycopg://postgres.gqvucymqgvuwdfpdagcd:fiNtecHadmiN@aws-1-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require"

def check_account():
    engine = create_engine(DATABASE_URL)
    with engine.connect() as session:
        query = text("SELECT * FROM meta_ad_accounts WHERE fb_account_id = 'act_891444314033867'")
        try:
            result = session.execute(query)
            row = result.fetchone()
            if row:
                print("Row found:", dict(row._mapping))
            else:
                print("No row found.")
        except Exception as e:
            print("Error:", e)

if __name__ == "__main__":
    check_account()
