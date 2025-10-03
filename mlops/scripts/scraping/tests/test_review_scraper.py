"""Unit tests for the ReviewScraper."""

import logging
from unittest.mock import MagicMock, patch

import pytest
from requests import HTTPError

from mlops.scripts.scraping.review_scraper import ReviewScraper, _get_domain_name

# Ensure logs are captured during tests
logging.basicConfig(level=logging.INFO)


@pytest.fixture
def mock_session():
    """Fixture for a mocked requests.Session."""
    with patch("requests.Session") as mock_session_class:
        mock_session_instance = MagicMock()
        mock_session_class.return_value = mock_session_instance
        yield mock_session_instance


@pytest.fixture
def scraper(mock_session):
    """Fixture for a ReviewScraper instance with a mocked session."""
    scraper_instance = ReviewScraper(api_key="test-api-key")
    scraper_instance.session = mock_session
    return scraper_instance


# --- Tests for _get_domain_name ---
@pytest.mark.parametrize(
    "url, expected_domain",
    [
        ("http://www.example.com/path", "example.com"),
        ("https://sub.example.co.uk/another?query=1", "sub.example.co.uk"),
        ("www.noscheme.com", "noscheme.com"),
        ("justdomain.com", "justdomain.com"),
        ("", "Unknown Source"),
        ("http://", "Unknown Source"),
        ("invalid-url-format", "Unknown Source"),
    ],
)
def test_get_domain_name(url, expected_domain):
    """Test the domain name extraction utility function."""
    assert _get_domain_name(url) == expected_domain


class TestReviewScraper:
    """Test suite for the ReviewScraper class."""

    def test_search_for_review_pages_success(self, scraper, mock_session):
        """Test successful search for review pages."""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "success": True,
            "data": [{"url": "http://review1.com", "title": "Review 1"}],
        }
        mock_session.post.return_value = mock_response

        results = scraper._search_for_review_pages(
            "Test Movie", "http://moviedb.com/movie/test", 3
        )

        assert len(results) == 1
        assert results[0]["url"] == "http://review1.com"
        mock_session.post.assert_called_once_with(
            "https://api.firecrawl.dev/v1/search",
            headers=scraper.headers,
            json={"query": "Test Movie movie reviews", "limit": 3},
        )

    def test_search_for_review_pages_tv_query(self, scraper, mock_session):
        """Test that the search query is adapted for TV shows."""
        mock_response = MagicMock()
        mock_response.json.return_value = {"success": True, "data": []}
        mock_session.post.return_value = mock_response

        scraper._search_for_review_pages(
            "Test Show", "http://moviedb.com/tv-show/test", 3
        )

        mock_session.post.assert_called_once()
        called_json = mock_session.post.call_args.kwargs["json"]
        assert called_json["query"] == "Test Show TV series reviews"

    def test_search_for_review_pages_api_error(self, scraper, mock_session):
        """Test handling of a request exception during search."""
        mock_session.post.side_effect = HTTPError("API Error")
        results = scraper._search_for_review_pages(
            "Test Movie", "http://moviedb.com/movie/test", 3
        )
        assert results == []

    def test_scrape_reviews_from_page_success(self, scraper, mock_session):
        """Test successful scraping of reviews from a page."""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "success": True,
            "data": {
                "json": [
                    {
                        "reviewer_name": "Critic A",
                        "review_text": "Great!",
                        "original_score": "5/5",
                    },
                    {"review_text": "  Bad!  "},
                ]
            },
        }
        mock_session.post.return_value = mock_response

        reviews = scraper._scrape_reviews_from_page(
            "http://review.com/page1", "Test Movie", 2
        )

        assert len(reviews) == 2
        assert reviews[0]["source_name"] == "Critic A"
        assert reviews[0]["review_text"] == "Great!"
        assert reviews[1]["source_name"] == "review.com"
        assert reviews[1]["review_text"] == "Bad!"

    def test_scrape_reviews_from_page_no_data(self, scraper, mock_session):
        """Test scraping a page that returns no review data."""
        mock_response = MagicMock()
        mock_response.json.return_value = {"success": True, "data": {"json": []}}
        mock_session.post.return_value = mock_response

        reviews = scraper._scrape_reviews_from_page(
            "http://review.com/page1", "Test Movie", 1
        )
        assert reviews == []

    @patch.object(ReviewScraper, "_scrape_reviews_from_page")
    @patch.object(ReviewScraper, "_search_for_review_pages")
    def test_fetch_reviews_for_item_success(
        self, mock_search, mock_scrape, scraper
    ):
        """Test the main orchestration method for fetching reviews."""
        mock_search.return_value = [
            {"url": "http://site1.com/rev"},
            {"url": "http://site2.com/rev"},
        ]
        mock_scrape.side_effect = [
            [{"review_text": "Amazing!"}],
            [{"review_text": "Good."}],
        ]

        reviews = scraper.fetch_reviews_for_item(
            "Test Movie", "http://moviedb.com/movie/test"
        )

        assert len(reviews) == 2
        mock_search.assert_called_once_with(
            "Test Movie", "http://moviedb.com/movie/test", search_limit=3
        )
        assert mock_scrape.call_count == 2

    @patch.object(ReviewScraper, "_search_for_review_pages")
    def test_fetch_reviews_for_item_no_search_results(
        self, mock_search, scraper
    ):
        """Test fetching reviews when the initial search returns no results."""
        mock_search.return_value = []
        reviews = scraper.fetch_reviews_for_item(
            "Test Movie", "http://moviedb.com/movie/test"
        )
        assert reviews == []

    @patch.object(ReviewScraper, "_scrape_reviews_from_page")
    @patch.object(ReviewScraper, "_search_for_review_pages")
    def test_fetch_reviews_for_item_max_total_reviews_limit(
        self, mock_search, mock_scrape, scraper
    ):
        """Test that the total number of collected reviews is respected."""
        mock_search.return_value = [
            {"url": "http://site1.com"},
            {"url": "http://site2.com"},
        ]
        mock_scrape.side_effect = [
            [{"review_text": "Review 1.1"}, {"review_text": "Review 1.2"}],
            [{"review_text": "Review 2.1"}],
        ]

        reviews = scraper.fetch_reviews_for_item(
            "Test Movie",
            "http://moviedb.com/movie/test",
            max_total_reviews=2,
        )

        assert len(reviews) == 2
        assert reviews[0]["review_text"] == "Review 1.1"
        assert reviews[1]["review_text"] == "Review 1.2"
        # Scrape should only be called once, as the limit is reached after the first call
        mock_scrape.assert_called_once()