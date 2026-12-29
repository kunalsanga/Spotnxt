# Distributed Competitor Intelligence Pipeline (Phase 1)

This project is a distributed, scalable platform for scraping competitor data (currently focused on Meta Ads). 
It leverages **Playwright** for headless scraping, **Redis Streams** for a robust distributed job queue, and **PostgreSQL** for storing extracted data.

## 🏗️ Architecture (Clean Architecture)

- **Scheduler (`app/scheduler`)**: Pushes structured scraping jobs to the queue.
- **Queue (`app/queue`)**: Uses Redis Streams and Consumer Groups to distribute jobs safely among concurrent workers.
- **Scraping Pipeline (`app/pipeline`)**: Orchestrates the business logic, enforcing the Single Responsibility Principle:
  1. `MetaAdsScraper`: Navigates to the page and fetches the HTML snapshot.
  2. `MetaExtractor`: Parses the HTML into structured Data Objects (Ads).
  3. `AdValidator`: Ensures data integrity.
  4. `PostgresStorage`: Saves valid ads to the database.
- **Workers (`app/workers`)**: Independent, horizontally scalable consumers that continuously process the pipeline.

---

## 🚀 Quickstart Guide

Follow these commands to set up and run the entire pipeline locally from scratch.

### 1. Start the Infrastructure (Redis & PostgreSQL)
Ensure Docker Desktop is running, then execute:
```powershell
docker compose up -d
```

**Option 2: Use the absolute path (No restart required)**
If you don't want to restart your terminal (e.g. if the 'docker' command is not recognized), you can run Docker directly using its full path:
```powershell
& "C:\Program Files\Docker\Docker\resources\bin\docker.exe" compose up -d
```
Once you get the Docker containers running using either method, your `python -m app.main worker` commands will connect successfully!

### 2. Set Up the Python Environment
This project requires Python 3.12 to ensure compatibility with pre-built binaries. Open a terminal and run these commands to set up your virtual environment and install dependencies:
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
playwright install
```

### 3. Start the Workers
Open up to 3 separate terminal windows (to see concurrency in action). **Make sure to activate the virtual environment in every new window** before starting a worker:

**Terminal 1:**
```powershell
.\.venv\Scripts\activate
python -m app.main worker --id Worker-1
```
**Terminal 2:**
```powershell
.\.venv\Scripts\activate
python -m app.main worker --id Worker-2
```
**Terminal 3:**
```powershell
.\.venv\Scripts\activate
python -m app.main worker --id Worker-3
```

### 4. Queue the Scraping Jobs
Open one final terminal window, activate the environment, and run the scheduler. This will push 5 jobs (Nike, Adidas, Apple, Samsung, Puma) into the Redis Stream. 
```powershell
.\.venv\Scripts\activate
python -m app.main scheduler
```
*You will immediately see the workers in the other terminals pick up the jobs and launch their Playwright browsers!*

### 5. Verify the Database Output
Once the workers finish extracting data, you can query the PostgreSQL database running inside Docker to see the results:
```powershell
& "C:\Program Files\Docker\Docker\resources\bin\docker.exe" exec -it competitiorscrapper-postgres-1 psql -U postgres -d postgres -c "SELECT brand, ad_id, status FROM ads;"
```

---

## 🔮 Future Phases Roadmap
- **Phase 2**: Implement the `ProxyManager` interface for robust IP rotation.
- **Phase 3**: Upgrade the Scheduler to run via intelligent, rule-based cron tasks.
- **Phase 4**: Implement the Dead Letter Queue (DLQ) for failed job retries.
- **Phase 5**: Integrate the `LLM Analyzer` module.
