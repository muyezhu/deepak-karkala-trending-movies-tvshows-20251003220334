"""Scraper for fetching reviews for movies and TV shows using Firecrawl API."""

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def load_env_vars():
    """Load environment variables from .env file in project root.

    Returns:
        str: The Firecrawl API key from environment variables.

    Raises:
        FileNotFoundError: If .env file is not found.
        ValueError: If FIRECRAWL_API_KEY is not set in .env file.
    """
    # Get the project root directory (3 levels up from this script)
    project_root = Path(__file__).resolve().parent.parent.parent
    env_path = project_root / ".env"

    if not env_path.exists():
        msg = (
            f".env file not found at {env_path}. "
            "Please create one with FIRECRAWL_API_KEY=your-api-key"
        )
        raise FileNotFoundError(msg)

    load_dotenv(env_path)

    api_key = os.getenv("FIRECRAWL_API_KEY")
    if not api_key:
        raise ValueError("FIRECRAWL_API_KEY not found in environment variables")

    return api_key


logger = logging.getLogger(__name__)


class ReviewScraper:
    """Scraper class for extracting reviews for movies and TV shows using Firecrawl API."""

    def __init__(self, api_key: str, max_retries: int = 3):
        """Initialize the review scraper.

        Args:
            api_key: Firecrawl API key for authentication.
            max_retries: Maximum number of retry attempts for failed requests.
        """
        self.api_key = api_key
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        # Setup session with retries
        self.session = requests.Session()
        retry_strategy = Retry(
            total=max_retries,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

        # Default configuration values
        self.review_search_limit = 5
        self.max_total_reviews_per_item = 5

    def _get_domain_name(self, url: str) -> str:
        """Extract the domain name from a URL to use as a plausible review source name."""
        try:
            # Handle URLs without scheme
            if url and not url.startswith(("http://", "https://", "ftp://")):
                if url.startswith("www."):
                    url = "http://" + url
                else:
                    # Try to handle bare domains
                    if "." in url and not url.startswith(".") and not url.endswith("."):
                        url = "http://" + url
                    else:
                        return "Unknown Source"

            parsed_url = urlparse(url)
            if not parsed_url.netloc:
                return "Unknown Source"
            return parsed_url.netloc.replace("www.", "")
        except Exception:
            logger.warning(f"Could not parse domain from URL: {url}")
            return "Unknown Source"

    def _search_for_review_pages(
        self, item_title: str, item_detail_url: str, search_limit: int
    ) -> List[Dict[str, Any]]:
        """Search for review pages using Firecrawl search API."""
        search_query = f"{item_title} movie reviews"
        if "tv-show" in item_detail_url or "series" in item_detail_url.lower():
            search_query = f"{item_title} TV series reviews"

        logger.info(f"Searching for reviews with query: '{search_query}'")
        try:
            response = self.session.post(
                "https://api.firecrawl.dev/v1/search",
                headers=self.headers,
                json={
                    "query": search_query,
                    "limit": search_limit,
                    "scrapeOptions": {
                        "formats": ["markdown"],  # We only need URLs and titles
                    },
                },
            )

            result = response.json()
            if result.get("success") and isinstance(result.get("data"), list):
                return result["data"]

            logger.warning(
                f"Unexpected format from review search for '{item_title}'. Response: {result}"
            )
            return []
        except Exception as e:
            logger.error(
                f"Error during Firecrawl search for '{item_title}': {e}",
                exc_info=True,
            )
            return []

    def _scrape_reviews_from_page(
        self,
        page_url: str,
        page_title: str,
        item_title: str,
        max_reviews_per_site: int,
    ) -> List[Dict[str, Any]]:
        """Scrape a single page for reviews using Firecrawl API."""
        page_reviews: List[Dict[str, Any]] = []
        logger.info(f"Attempting to scrape reviews from: {page_url} (Title: {page_title})")

        review_extract_prompt = (
            f"Extract up to {max_reviews_per_site} distinct reviews from this page. "
            "For each review, provide: the review text itself (review_text), "
            "any stated original score or rating (original_score, e.g., '8/10', '4 stars', 'A-'), "
            "and the name of the reviewer or publication if clearly identifiable (reviewer_name). "
            "Focus on actual review content, not summaries or metadata about the movie/show itself."
        )

        review_extract_schema = {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "reviewer_name": {
                        "type": "string",
                        "description": "Name of the reviewer or publication",
                    },
                    "review_text": {
                        "type": "string",
                        "description": "The full text of the review",
                    },
                    "original_score": {
                        "type": "string",
                        "description": "The score given in the review, as text",
                    },
                },
                "required": ["review_text"],
            },
        }

        try:
            response = self.session.post(
                "https://api.firecrawl.dev/v1/scrape",
                headers=self.headers,
                json={
                    "url": page_url,
                    "formats": ["extract"],
                    "waitFor": 3000,  # Shorter wait for review pages
                    "onlyMainContent": True,
                    "extract": {
                        "prompt": review_extract_prompt,
                        "schema": review_extract_schema,
                    },
                },
            )

            result = response.json()
            extracted_data = None

            if result.get("success") and result.get("data", {}).get("extract"):
                extracted_data = result["data"]["extract"]

            if extracted_data and isinstance(extracted_data, list):
                logger.info(
                    f"Successfully extracted {len(extracted_data)} review items from {page_url}"
                )
                for review_data in extracted_data[:max_reviews_per_site]:
                    if isinstance(review_data, dict) and review_data.get("review_text"):
                        full_review = {
                            "source_name": review_data.get("reviewer_name")
                            or self._get_domain_name(page_url),
                            "review_text": review_data["review_text"].strip(),
                            "original_score": review_data.get("original_score"),
                            "review_url": page_url,
                        }
                        page_reviews.append(full_review)
                    else:
                        logger.warning(
                            f"Skipping invalid review data from {page_url}: {review_data}"
                        )
            else:
                logger.warning(
                    f"No reviews extracted or unexpected format from {page_url}. Response: {result}"
                )
        except Exception as e:
            logger.error(
                f"Error scraping review page {page_url} for '{item_title}': {e}",
                exc_info=True,
            )

        return page_reviews

    def fetch_reviews_for_item(
        self,
        item_title: str,
        item_detail_url: str,
        max_search_results_to_process: int = 3,
        max_reviews_per_site: int = 1,
    ) -> List[Dict[str, Any]]:
        """Fetch reviews for a given movie/TV show using Firecrawl search and scrape.

        Args:
            item_title: Title of the movie/TV show.
            item_detail_url: URL of the item's detail page (for context).
            max_search_results_to_process: Maximum number of search results to scrape.
            max_reviews_per_site: Maximum reviews to extract from a single site.

        Returns:
            List of dictionaries containing review information.
        """
        logger.info(f"Fetching reviews for: '{item_title}' (Source URL: {item_detail_url})")

        search_results = self._search_for_review_pages(
            item_title, item_detail_url, self.review_search_limit
        )

        if not search_results:
            logger.info(f"No search results found for review query for '{item_title}'")
            return []

        logger.info(
            f"Found {len(search_results)} potential review pages for '{item_title}'. "
            f"Processing top {max_search_results_to_process}."
        )

        collected_reviews: List[Dict[str, Any]] = []
        for result in search_results[:max_search_results_to_process]:
            if len(collected_reviews) >= self.max_total_reviews_per_item:
                logger.info(
                    f"Reached max total reviews ({self.max_total_reviews_per_item}) "
                    f"for {item_title}."
                )
                break

            page_url = result.get("url")
            page_title = result.get("title", "Unknown Page")

            if not page_url:
                logger.warning(f"Search result for '{item_title}' missing URL: {result}")
                continue

            reviews_from_page = self._scrape_reviews_from_page(
                page_url,
                page_title,
                item_title,
                max_reviews_per_site,
            )

            for review in reviews_from_page:
                if len(collected_reviews) < self.max_total_reviews_per_item:
                    collected_reviews.append(review)
                else:
                    break  # Break inner loop if max_total_reviews reached

            time.sleep(1)  # Rate limiting between page scrapes

        if not collected_reviews:
            logger.info(f"No reviews ultimately collected for '{item_title}'.")
        else:
            logger.info(
                f"Successfully collected {len(collected_reviews)} reviews for '{item_title}'."
            )

        return collected_reviews


def fetch_reviews_for_item(
    item_title: str,
    item_detail_url: str,
    max_search_results_to_process: int = 3,
    max_reviews_per_site: int = 1,
    firecrawl_api_key: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch reviews for a given movie/TV show using Firecrawl search and scrape.

    This is a convenience function that maintains backward compatibility with the
    existing interface while using the new ReviewScraper class.

    Args:
        item_title: Title of the movie/TV show.
        item_detail_url: URL of the item's detail page (for context).
        max_search_results_to_process: Maximum number of search results to scrape.
        max_reviews_per_site: Maximum reviews to extract from a single site.
        firecrawl_api_key: Optional API key. If not provided, will be loaded from environment.

    Returns:
        List of dictionaries containing review information.
    """
    if not firecrawl_api_key:
        firecrawl_api_key = load_env_vars()

    scraper = ReviewScraper(api_key=firecrawl_api_key)
    return scraper.fetch_reviews_for_item(
        item_title,
        item_detail_url,
        max_search_results_to_process,
        max_reviews_per_site,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    api_key = load_env_vars()
    scraper = ReviewScraper(api_key=api_key)

    sample_movie_title = "Inception"
    sample_movie_url = "https://www.justwatch.com/us/movie/inception"

    print(
        f"Fetching reviews for '{sample_movie_title}' using Firecrawl Search & Scrape..."
    )
    movie_reviews = scraper.fetch_reviews_for_item(
        sample_movie_title,
        sample_movie_url,
        max_search_results_to_process=2,
        max_reviews_per_site=1,
    )

    if movie_reviews:
        print(
            f"\n--- Collected Reviews for {sample_movie_title} ({len(movie_reviews)}) ---"
        )
        for i, rev in enumerate(movie_reviews):
            print(f"Review {i + 1}:")
            print(f"  Source: {rev.get('source_name')}")
            print(f"  URL: {rev.get('review_url')}")
            print(f"  Score: {rev.get('original_score', 'N/A')}")
            print(f"  Text: {rev.get('review_text', '')[:200]}...")
            print("---")
    else:
        print(f"No reviews found for '{sample_movie_title}'.")

    sample_tv_show_title = "Breaking Bad"
    sample_tv_show_url = "https://www.justwatch.com/us/tv-show/breaking-bad"

    print(
        f"\nFetching reviews for '{sample_tv_show_title}' using Firecrawl Search & Scrape..."
    )
    tv_reviews = scraper.fetch_reviews_for_item(
        sample_tv_show_title,
        sample_tv_show_url,
        max_search_results_to_process=2,
        max_reviews_per_site=1,
    )

    if tv_reviews:
        print(
            f"\n--- Collected Reviews for {sample_tv_show_title} ({len(tv_reviews)}) ---"
        )
        for i, rev in enumerate(tv_reviews):
            print(f"Review {i + 1}:")
            print(f"  Source: {rev.get('source_name')}")
            print(f"  URL: {rev.get('review_url')}")
            print(f"  Score: {rev.get('original_score', 'N/A')}")
            print(f"  Text: {rev.get('review_text', '')[:200]}...")
            print("---")
    else:
        print(f"No reviews found for '{sample_tv_show_title}'.")