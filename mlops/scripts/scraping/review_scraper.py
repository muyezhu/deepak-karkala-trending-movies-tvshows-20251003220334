"""Scraper for fetching reviews for movies and TV shows using Firecrawl API."""

import logging
import os
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)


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


def _get_domain_name(url: str) -> str:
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


class ReviewScraper:
    """Scraper for fetching movie/TV show reviews using Firecrawl API."""

    def __init__(self, api_key: str, max_retries: int = 3):
        """Initialize the ReviewScraper.

        Args:
            api_key: Your Firecrawl API key.
            max_retries: Maximum number of retries for requests.
        """
        self.api_key = api_key
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        self.session = requests.Session()
        retry_strategy = Retry(
            total=max_retries,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("https://", adapter)

    def _search_for_review_pages(
        self, item_title: str, item_detail_url: str, search_limit: int
    ) -> List[Dict[str, Any]]:
        """Search for review pages using Firecrawl's search API."""
        search_query = f"{item_title} movie reviews"
        if "tv-show" in item_detail_url or "series" in item_detail_url.lower():
            search_query = f"{item_title} TV series reviews"

        logger.info(f"Searching for reviews with query: '{search_query}'")
        try:
            response = self.session.post(
                "https://api.firecrawl.dev/v1/search",
                headers=self.headers,
                json={"query": search_query, "limit": search_limit},
            )
            response.raise_for_status()
            results = response.json()
            if results.get("success") and isinstance(results.get("data"), list):
                return results["data"]
            logger.warning(f"Unexpected format from review search for '{item_title}': {results}")
            return []
        except requests.RequestException as e:
            logger.error(f"Error during Firecrawl search for '{item_title}': {e}", exc_info=True)
            return []

    def _scrape_reviews_from_page(
        self,
        page_url: str,
        item_title: str,
        max_reviews_per_site: int,
    ) -> List[Dict[str, Any]]:
        """Scrape a single page for reviews using Firecrawl's scrape API."""
        logger.info(f"Attempting to scrape reviews from: {page_url}")
        review_extract_prompt = (
            f"Extract up to {max_reviews_per_site} distinct reviews for the movie or TV show '{item_title}'. "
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
                    "reviewer_name": {"type": "string"},
                    "review_text": {"type": "string"},
                    "original_score": {"type": "string"},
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
                    "formats": ["json"],
                    "jsonOptions": {
                        "prompt": review_extract_prompt,
                        "schema": review_extract_schema,
                    },
                    "onlyMainContent": True,
                    "waitFor": 3000,
                },
            )
            response.raise_for_status()
            result = response.json()

            if result.get("success") and result.get("data", {}).get("json"):
                extracted_data = result["data"]["json"]
                page_reviews = []
                # The schema expects an array, but the API might return a single object if only one review is found.
                if isinstance(extracted_data, dict):
                    extracted_data = [extracted_data]

                for review_data in extracted_data[:max_reviews_per_site]:
                    if isinstance(review_data, dict) and review_data.get("review_text"):
                        full_review = {
                            "source_name": review_data.get("reviewer_name") or _get_domain_name(page_url),
                            "review_text": review_data["review_text"].strip(),
                            "original_score": review_data.get("original_score"),
                            "review_url": page_url,
                        }
                        page_reviews.append(full_review)
                return page_reviews
            logger.warning(f"No reviews extracted from {page_url}. Response: {result}")
            return []
        except requests.RequestException as e:
            logger.error(f"Error scraping review page {page_url} for '{item_title}': {e}", exc_info=True)
            return []

    def fetch_reviews_for_item(
        self,
        item_title: str,
        item_detail_url: str,
        max_search_results: int = 3,
        max_reviews_per_site: int = 1,
        max_total_reviews: int = 5,
    ) -> List[Dict[str, Any]]:
        """Fetch reviews for a given movie/TV show."""
        logger.info(f"Fetching reviews for: '{item_title}'")
        search_results = self._search_for_review_pages(item_title, item_detail_url, search_limit=max_search_results)

        if not search_results:
            logger.info(f"No search results found for '{item_title}'")
            return []

        logger.info(f"Found {len(search_results)} potential review pages for '{item_title}'.")
        collected_reviews: List[Dict[str, Any]] = []
        for result in search_results:
            if len(collected_reviews) >= max_total_reviews:
                logger.info(f"Reached max total reviews ({max_total_reviews}) for {item_title}.")
                break

            page_url = result.get("url")
            if not page_url:
                continue

            reviews_from_page = self._scrape_reviews_from_page(
                page_url, item_title, max_reviews_per_site
            )
            for review in reviews_from_page:
                if len(collected_reviews) < max_total_reviews:
                    collected_reviews.append(review)

        logger.info(f"Successfully collected {len(collected_reviews)} reviews for '{item_title}'.")
        return collected_reviews


def main():
    """Main function to test the review scraper."""
    logging.basicConfig(level=logging.INFO)
    try:
        api_key = load_env_vars()
        scraper = ReviewScraper(api_key=api_key)

        sample_movie_title = "The Matrix"
        sample_movie_url = "https://www.justwatch.com/us/movie/the-matrix"
        print(f"\nFetching reviews for '{sample_movie_title}'...")
        movie_reviews = scraper.fetch_reviews_for_item(sample_movie_title, sample_movie_url)
        if movie_reviews:
            print(f"--- Collected {len(movie_reviews)} reviews for {sample_movie_title} ---")
            for i, rev in enumerate(movie_reviews):
                print(f"  Review {i + 1}:")
                print(f"    Source: {rev.get('source_name')}")
                print(f"    Score: {rev.get('original_score', 'N/A')}")
                print(f"    Text: {rev.get('review_text', '')[:150]}...")
        else:
            print(f"No reviews found for '{sample_movie_title}'.")

    except (FileNotFoundError, ValueError) as e:
        logger.error(f"Setup error: {e}")


if __name__ == "__main__":
    main()