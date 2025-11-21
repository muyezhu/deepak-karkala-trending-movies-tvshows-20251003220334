"""Integration tests for the ReviewScraper that hit the actual Firecrawl API."""

import logging
import os

import pytest

from mlops.scripts.scraping.review_scraper import ReviewScraper, load_env_vars

# Ensure logs are captured during tests
logging.basicConfig(level=logging.INFO)

# Load the API key from .env file at the project root
# This is wrapped in a try-except block to avoid errors in CI environments
# where the .env file might not exist.
try:
    API_KEY = load_env_vars()
except (FileNotFoundError, ValueError):
    API_KEY = os.getenv("FIRECRAWL_API_KEY")


@pytest.mark.skipif(
    not API_KEY, reason="FIRECRAWL_API_KEY environment variable not set"
)
def test_integration_fetch_reviews_for_item_movie():
    """
    Integration test to fetch reviews for a well-known movie.
    This test makes a real API call to Firecrawl.
    """
    scraper = ReviewScraper(api_key=API_KEY)
    item_title = "The Godfather"
    item_detail_url = "https://www.metacritic.com/movie/the-godfather/"

    # Act
    reviews = scraper.fetch_reviews_for_item(
        item_title=item_title,
        item_detail_url=item_detail_url,
        max_search_results=2,  # Limit search results to keep test fast
        max_total_reviews=1,  # We only need one successful review to pass
    )

    # Assert
    assert isinstance(reviews, list)
    assert len(reviews) > 0, "Should find at least one review for a major movie"

    # Check the structure of the first review
    first_review = reviews[0]
    assert "source_name" in first_review
    assert "review_text" in first_review
    assert "original_score" in first_review  # Can be None, but key should exist
    assert "review_url" in first_review

    assert isinstance(first_review["review_text"], str)
    assert len(first_review["review_text"]) > 10  # Should be a meaningful review
    logging.info(f"Successfully fetched {len(reviews)} review(s) for '{item_title}'.")
    logging.info(f"Sample review: {first_review}")


@pytest.mark.skipif(
    not API_KEY, reason="FIRECRAWL_API_KEY environment variable not set"
)
@pytest.mark.integration
def test_integration_fetch_reviews_for_item_tv_show():
    """
    Integration test to fetch reviews for a well-known TV show.
    This test makes a real API call to Firecrawl.
    It should confirm end-to-end functionality, but tolerate upstream API errors.
    """
    scraper = ReviewScraper(api_key=API_KEY)
    item_title = "Breaking Bad"
    item_detail_url = "https://www.metacritic.com/tv/breaking-bad/"

    # Act
    reviews = scraper.fetch_reviews_for_item(
        item_title=item_title,
        item_detail_url=item_detail_url,
        max_search_results=2,
        max_total_reviews=1,
    )

    # Assert: structural expectations first
    assert isinstance(reviews, list), "fetch_reviews_for_item should always return a list"

    # Handle flaky API results gracefully
    if not reviews:
        pytest.skip("Firecrawl API returned no data (possibly 500/403). Skipping content assertions.")

    # Continue with content validation only if reviews exist
    first_review = reviews[0]
    assert "review_text" in first_review and first_review["review_text"].strip(), \
        "Each review should contain non-empty review_text"

    logging.info(f"✅ Successfully fetched {len(reviews)} review(s) for '{item_title}'.")
    logging.info(f"Sample review: {first_review}")
