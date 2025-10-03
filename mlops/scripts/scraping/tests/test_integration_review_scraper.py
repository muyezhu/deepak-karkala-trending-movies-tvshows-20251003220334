"""Integration tests for the review scraper module."""

import logging
import os
from unittest.mock import patch

import pytest

from mlops.scripts.scraping.review_scraper import ReviewScraper, load_env_vars


# Configure logging for tests
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@pytest.fixture(scope="module")
def api_key():
    """Get API key from environment or skip test if not available."""
    try:
        api_key = load_env_vars()
        return api_key
    except (FileNotFoundError, ValueError) as e:
        pytest.skip(f"Skipping integration test: {e}")


@pytest.fixture
def scraper(api_key):
    """Create a ReviewScraper instance for testing."""
    return ReviewScraper(api_key=api_key)


@pytest.mark.integration
class TestReviewScraperIntegration:
    """Integration tests for the ReviewScraper class."""

    def test_search_for_movie_reviews(self, scraper):
        """Test searching for movie reviews using the Firecrawl API."""
        # Use a well-known movie that should have reviews
        item_title = "The Shawshank Redemption"
        item_url = "https://www.justwatch.com/us/movie/the-shawshank-redemption"

        search_results = scraper._search_for_review_pages(
            item_title, item_url, search_limit=3
        )

        assert isinstance(search_results, list)
        assert len(search_results) > 0, f"No search results found for {item_title}"

        # Verify structure of search results
        for result in search_results:
            assert isinstance(result, dict)
            assert "url" in result
            assert "title" in result
            assert isinstance(result["url"], str)
            assert result["url"].startswith("http")

        logger.info(f"Found {len(search_results)} search results for {item_title}")

    def test_search_for_tv_show_reviews(self, scraper):
        """Test searching for TV show reviews using the Firecrawl API."""
        # Use a well-known TV show
        item_title = "Breaking Bad"
        item_url = "https://www.justwatch.com/us/tv-show/breaking-bad"

        search_results = scraper._search_for_review_pages(
            item_title, item_url, search_limit=3
        )

        assert isinstance(search_results, list)
        assert len(search_results) > 0, f"No search results found for {item_title}"

        # Verify the search query includes "TV series" for TV shows
        # This is tested indirectly by checking we get results
        logger.info(f"Found {len(search_results)} search results for TV show {item_title}")

    def test_scrape_single_review_page(self, scraper):
        """Test scraping a single review page."""
        # First, search for review pages
        item_title = "The Dark Knight"
        item_url = "https://www.justwatch.com/us/movie/the-dark-knight"

        search_results = scraper._search_for_review_pages(
            item_title, item_url, search_limit=5
        )

        if not search_results:
            pytest.skip(f"No search results found for {item_title}")

        # Try to scrape the first result
        first_result = search_results[0]
        page_url = first_result["url"]
        page_title = first_result.get("title", "Unknown")

        reviews = scraper._scrape_reviews_from_page(
            page_url, page_title, item_title, max_reviews_per_site=2
        )

        # We might not always get reviews (depends on the page structure)
        # but the function should not crash
        assert isinstance(reviews, list)

        if reviews:
            # Verify structure of reviews
            for review in reviews:
                assert isinstance(review, dict)
                assert "source_name" in review
                assert "review_text" in review
                assert "original_score" in review  # Can be None
                assert "review_url" in review
                assert review["review_url"] == page_url

            logger.info(f"Successfully scraped {len(reviews)} reviews from {page_url}")
        else:
            logger.info(f"No reviews extracted from {page_url} (might be due to page structure)")

    def test_fetch_reviews_complete_flow(self, scraper):
        """Test the complete review fetching flow for a movie."""
        # Use a popular recent movie likely to have reviews
        item_title = "Oppenheimer"
        item_url = "https://www.justwatch.com/us/movie/oppenheimer-2023"

        reviews = scraper.fetch_reviews_for_item(
            item_title,
            item_url,
            max_search_results_to_process=3,
            max_reviews_per_site=1,
        )

        assert isinstance(reviews, list)

        if reviews:
            logger.info(f"Collected {len(reviews)} reviews for {item_title}")

            # Verify structure and content of reviews
            for review in reviews:
                assert isinstance(review, dict)
                assert "source_name" in review
                assert "review_text" in review
                assert "original_score" in review
                assert "review_url" in review

                # Verify review text is not empty
                assert review["review_text"]
                assert len(review["review_text"].strip()) > 0

                # Verify URL is valid
                assert review["review_url"].startswith("http")

                logger.info(f"Review from {review['source_name']}: {review['review_text'][:100]}...")
        else:
            logger.warning(f"No reviews collected for {item_title} (API might be rate limited)")

    def test_fetch_reviews_respects_limits(self, scraper):
        """Test that review fetching respects the configured limits."""
        # Configure specific limits
        scraper.max_total_reviews_per_item = 2
        scraper.review_search_limit = 5

        item_title = "Avatar"
        item_url = "https://www.justwatch.com/us/movie/avatar"

        reviews = scraper.fetch_reviews_for_item(
            item_title,
            item_url,
            max_search_results_to_process=3,
            max_reviews_per_site=2,
        )

        assert isinstance(reviews, list)
        assert len(reviews) <= 2, f"Expected at most 2 reviews, got {len(reviews)}"

        if reviews:
            logger.info(f"Successfully limited reviews to {len(reviews)} for {item_title}")

    def test_handle_invalid_url(self, scraper):
        """Test handling of invalid or non-existent content."""
        item_title = "This Movie Does Not Exist 12345"
        item_url = "https://www.justwatch.com/us/movie/nonexistent-12345"

        reviews = scraper.fetch_reviews_for_item(
            item_title,
            item_url,
            max_search_results_to_process=2,
            max_reviews_per_site=1,
        )

        assert isinstance(reviews, list)
        # Should handle gracefully and return empty list or very few results
        logger.info(f"Handled non-existent movie gracefully, got {len(reviews)} reviews")


@pytest.mark.integration
def test_review_scraper_with_env_api_key():
    """Test the review scraper using API key from environment."""
    # This test uses the environment variable directly
    try:
        api_key = load_env_vars()
    except (FileNotFoundError, ValueError) as e:
        pytest.skip(f"Skipping test: {e}")

    scraper = ReviewScraper(api_key=api_key)

    # Quick smoke test
    item_title = "The Matrix"
    item_url = "https://www.justwatch.com/us/movie/the-matrix"

    reviews = scraper.fetch_reviews_for_item(
        item_title,
        item_url,
        max_search_results_to_process=1,
        max_reviews_per_site=1,
    )

    assert isinstance(reviews, list)
    logger.info(f"Environment API key test: collected {len(reviews)} reviews")


if __name__ == "__main__":
    # Run a quick test when executed directly
    logging.basicConfig(level=logging.INFO)

    try:
        api_key = load_env_vars()
        scraper = ReviewScraper(api_key=api_key)

        print("Running quick integration test...")
        reviews = scraper.fetch_reviews_for_item(
            "Inception",
            "https://www.justwatch.com/us/movie/inception",
            max_search_results_to_process=2,
            max_reviews_per_site=1,
        )

        print(f"Successfully fetched {len(reviews)} reviews")
        if reviews:
            print(f"First review from {reviews[0]['source_name']}: {reviews[0]['review_text'][:100]}...")
    except Exception as e:
        print(f"Integration test failed: {e}")