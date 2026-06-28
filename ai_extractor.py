"""
ai_extractor.py
===============================================================================
The "Eyes" of the AutoNav Autonomous Browser Agent.
Uses Crawl4AI for high-speed, LLM-optimized data extraction and scraping.

It receives URLs and extraction prompts/schemas, and returns structured JSON.
This bypasses the need for full browser-use DOM rendering when the goal
is simply to extract structured information (like pricing, tables, research data).
"""

import json
from typing import Any, Optional, Type
from pydantic import BaseModel
import asyncio

try:
    from crawl4ai import AsyncWebCrawler
    from crawl4ai.extraction_strategy import LLMExtractionStrategy
    CRAWL4AI_AVAILABLE = True
except ImportError:
    CRAWL4AI_AVAILABLE = False


async def extract_structured_data(
    url: str,
    prompt: str,
    schema: Optional[Type[BaseModel]] = None,
    api_token: Optional[str] = None,
    provider: str = "openai/gpt-4o"
) -> dict[str, Any]:
    """
    Crawl a URL and extract structured data based on the given prompt and schema.
    
    :param url: The target URL to extract data from.
    :param prompt: Instruction for the LLM on what to extract.
    :param schema: Pydantic model class for structured extraction.
    :param api_token: LLM API token.
    :param provider: Model provider string.
    :return: A dictionary containing the extracted data and metadata.
    """
    if not CRAWL4AI_AVAILABLE:
        return {"ok": False, "error": "crawl4ai is not installed."}

    # Set up the extraction strategy
    kwargs = {
        "instruction": prompt,
    }
    
    try:
        # Crawl4AI 0.9.0+
        from crawl4ai import LLMConfig
        kwargs["llm_config"] = LLMConfig(provider=provider, api_token=api_token)
    except ImportError:
        # Older versions
        kwargs["provider"] = provider
        kwargs["api_token"] = api_token

    if schema:
        kwargs["schema"] = schema.model_json_schema()
        kwargs["extraction_type"] = "schema"
    
    strategy = LLMExtractionStrategy(**kwargs)

    try:
        async with AsyncWebCrawler() as crawler:
            result = await crawler.arun(
                url=url,
                extraction_strategy=strategy,
                bypass_cache=True,
            )
            
            if not result.success:
                return {"ok": False, "error": f"Failed to crawl {url}: {result.error_message}"}

            extracted_content = result.extracted_content
            
            # Attempt to parse if it's a JSON string
            if isinstance(extracted_content, str):
                try:
                    extracted_content = json.loads(extracted_content)
                except json.JSONDecodeError:
                    pass
            
            return {
                "ok": True,
                "url": url,
                "data": extracted_content,
            }
    except Exception as e:
        return {"ok": False, "error": str(e)}

def _run_extract_sync(url: str, prompt: str, api_token: Optional[str] = None) -> dict[str, Any]:
    """Sync wrapper for the agent loop."""
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(extract_structured_data(url, prompt, api_token=api_token))
