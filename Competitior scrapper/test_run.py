import asyncio
from app.queue.producer import JobProducer
from app.schemas.job import Job

async def main():
    producer = JobProducer()
    job = await producer.push_job("Nike")
    print(f"Pushed job {job.job_id} for brand {job.brand}")

if __name__ == "__main__":
    asyncio.run(main())
