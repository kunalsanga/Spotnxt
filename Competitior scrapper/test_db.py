import asyncio
import asyncpg

async def main():
    conn = await asyncpg.connect('postgresql://postgres:postgres@127.0.0.1:5432/postgres')
    records = await conn.fetch("SELECT * FROM ads")
    print("Ads found:", records)
    await conn.close()

asyncio.run(main())
