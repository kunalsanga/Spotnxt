import httpx
from bs4 import BeautifulSoup
import asyncio

async def run():
    resp = await httpx.AsyncClient().get('https://html.duckduckgo.com/html/?q=site:amazon.in+B000LQUA6M', headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
    soup = BeautifulSoup(resp.text, 'html.parser')
    title_el = soup.find('h2', class_='result__title')
    print("Title:", title_el.text.strip() if title_el else 'No title')
    
    snippet_el = soup.find('a', class_='result__snippet')
    print("Snippet:", snippet_el.text.strip() if snippet_el else 'No snip')

asyncio.run(run())
