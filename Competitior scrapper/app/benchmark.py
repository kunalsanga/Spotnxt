import asyncio
import time
import os
import sys
import psutil
import json
from datetime import datetime

# Ensure app is in path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.pipeline.scraping_pipeline import ScrapingPipeline
from app.scraper.factory import ScraperFactory
from app.extractor.meta_extractor import MetaExtractor
from app.validator.ad_validator import AdValidator
from app.storage.postgres_storage import PostgresStorage
from app.schemas.job import Job
import uuid

class MockStorage(PostgresStorage):
    """Mock storage so we don't pollute the DB during benchmarks."""
    async def initialize(self): pass
    async def update_job_status(self, job_id, status): pass
    async def save_metadata(self, ad): pass
    async def ad_exists(self, meta_ad_id=None, landing_url=None, creative_hash=None): return False

async def run_benchmark(scraper_type: str, brand: str) -> dict:
    print(f"\n--- Starting Benchmark for {scraper_type} ---")
    
    # Process Metrics
    process = psutil.Process(os.getpid())
    start_memory = process.memory_info().rss
    start_cpu_times = process.cpu_times()
    
    # Time Startup
    t0 = time.time()
    scraper = ScraperFactory.create(scraper_type)
    startup_time = time.time() - t0
    print(f"{scraper_type} instantiated in {startup_time:.4f}s")

    # Dependency Injection
    extractor = MetaExtractor()
    validator = AdValidator()
    storage = MockStorage()

    pipeline = ScrapingPipeline(
        scraper=scraper,
        extractor=extractor,
        validator=validator,
        storage=storage,
        worker_id=f"benchmark-{scraper_type}"
    )

    job = Job(job_id=str(uuid.uuid4()), brand=brand)
    
    success, metrics = await pipeline.process_job(job)

    # Process Metrics post-run
    end_memory = process.memory_info().rss
    end_cpu_times = process.cpu_times()
    
    memory_used_mb = (end_memory - start_memory) / (1024 * 1024)
    cpu_used = (end_cpu_times.user - start_cpu_times.user) + (end_cpu_times.system - start_cpu_times.system)

    # Combine Results
    result = {
        "scraper_type": scraper_type,
        "success": success,
        "startup_time_s": startup_time,
        "total_runtime_s": metrics.get("total_runtime", 0),
        "ads_found": metrics.get("found", 0) + metrics.get("failed", 0) + metrics.get("skipped", 0),
        "valid_ads": metrics.get("found", 0),
        "failed_ads": metrics.get("failed", 0),
        "skipped_ads": metrics.get("skipped", 0),
        "time_per_ad_s": metrics.get("time_per_ad", 0),
        "memory_used_mb": memory_used_mb,
        "cpu_time_used_s": cpu_used,
        "capabilities": getattr(scraper, "capabilities", {})
    }
    
    return result

def write_markdown_report(results: list, filepath: str):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write("# Playwright vs PinchTab Benchmark Report\n\n")
        
        f.write("## Performance Metrics\n\n")
        f.write("| Metric | Playwright | PinchTab |\n")
        f.write("|--------|------------|----------|\n")
        
        pw = next((r for r in results if r["scraper_type"] == "playwright"), {})
        pt = next((r for r in results if r["scraper_type"] == "pinchtab"), {})
        
        metrics = [
            ("Total Runtime (s)", "total_runtime_s"),
            ("Startup Time (s)", "startup_time_s"),
            ("Memory Used (MB)", "memory_used_mb"),
            ("CPU Time (s)", "cpu_time_used_s"),
            ("Total Ads Processed", "ads_found"),
            ("Valid Ads", "valid_ads"),
            ("Failed Ads", "failed_ads"),
            ("Avg Time Per Ad (s)", "time_per_ad_s")
        ]
        
        for label, key in metrics:
            val_pw = pw.get(key, 'N/A')
            if isinstance(val_pw, float): val_pw = round(val_pw, 2)
            val_pt = pt.get(key, 'N/A')
            if isinstance(val_pt, float): val_pt = round(val_pt, 2)
            f.write(f"| {label} | {val_pw} | {val_pt} |\n")
            
        f.write("\n## PinchTab Capabilities\n\n")
        f.write("```json\n")
        f.write(json.dumps(pt.get("capabilities", {}), indent=2))
        f.write("\n```\n\n")
        
        f.write("## Architecture & Feature Comparison\n\n")
        f.write("- **Browser Reuse**: PinchTab supports pooling out-of-the-box via HTTP. Playwright requires manual context management.\n")
        f.write("- **LLM Suitability**: PinchTab returns lightweight accessibility trees, whereas Playwright returns raw HTML (high token cost).\n")
        f.write("- **Resource Usage**: Playwright spins up local Chromium instances (high RAM). PinchTab offloads rendering to its standalone server.\n")
        
        f.write("\n## Production Recommendation\n\n")
        f.write("Based on the benchmark, if PinchTab's server is healthy and successfully returns accessibility trees matching our extraction logic, it is highly recommended as the primary backend for LLM-based parsing and stealth operations. Playwright remains a solid fallback.\n")

async def main():
    brand = "Nike"
    
    # 1. Playwright
    pw_result = await run_benchmark("playwright", brand)
    
    # 2. PinchTab
    pt_result = await run_benchmark("pinchtab", brand)
    
    results = [pw_result, pt_result]
    
    # Save JSON
    reports_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "reports")
    os.makedirs(reports_dir, exist_ok=True)
    
    with open(os.path.join(reports_dir, "benchmark.json"), "w") as f:
        json.dump(results, f, indent=2)
        
    # Save Markdown
    write_markdown_report(results, os.path.join(reports_dir, "benchmark.md"))
    print("\nBenchmark complete! Reports saved to reports/")

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    asyncio.run(main())
