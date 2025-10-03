import logging
import os

import pytest

from mlops.scripts.scraping.review_scraper import fetch_reviews_for_item

logging.basicConfig(level=logging.INFO)

pytestmark = pytest.mark.skipif(
    not os.getenv("FIRECRAWL_API_KEY"),
    reason="FIRECRAWL_API_KEY environment variable not set",
)


@pytest.mark.integration
def test_fetch_reviews_integration() -> None:
    title = "Inception"
    url = "https://www.justwatch.com/us/movie/inception"
    reviews = fetch_reviews_for_item(
        title,
        url,
        max_search_results_to_process=2,
        max_reviews_per_site=1,
    )

    assert isinstance(reviews, list)
    assert reviews, "Expected at least one review to be scraped"
    for review in reviews:
        assert "review_text" in review and isinstance(review["review_text"], str)
        assert review["review_text"].strip()
        assert "review_url" in review and isinstance(review["review_url"], str)
        assert "source_name" in review and isinstance(review["source_name"], str)
