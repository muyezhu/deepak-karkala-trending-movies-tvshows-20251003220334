"""Unit tests for the review scraper module."""

import logging
from unittest.mock import MagicMock, Mock, call, patch

import pytest

from mlops.scripts.scraping.review_scraper import (
    ReviewScraper,
    fetch_reviews_for_item,
)


# Ensure logs are captured during tests
logging.basicConfig(level=logging.INFO)


@pytest.fixture
def mock_api_key():
    """Fixture to provide a mock API key."""
    return "test-api-key"


@pytest.fixture
def review_scraper(mock_api_key):
    """Fixture to create a ReviewScraper instance with mocked session."""
    with patch("mlops.scripts.scraping.review_scraper.requests.Session"):
        scraper = ReviewScraper(api_key=mock_api_key)
        scraper.session = MagicMock()
        return scraper


# --- Tests for _get_domain_name ---
@pytest.mark.parametrize(
    "url, expected_domain",
    [
        ("http://www.example.com/path", "example.com"),
        ("https://sub.example.co.uk/another?query=1", "sub.example.co.uk"),
        ("ftp://example.com", "example.com"),
        ("www.noscheme.com", "noscheme.com"),
        ("justdomain.com", "justdomain.com"),
        ("", "Unknown Source"),  # Edge case: empty URL
        ("http://", "Unknown Source"),  # Edge case: scheme only
        ("invalid-url-format", "Unknown Source"),
    ],
)
def test_get_domain_name(review_scraper, url, expected_domain):
    assert review_scraper._get_domain_name(url) == expected_domain


# --- Tests for _search_for_review_pages ---
def test_search_for_review_pages_success(review_scraper):
    mock_response = Mock()
    mock_response.json.return_value = {
        "success": True,
        "data": [
            {"url": "http://review1.com", "title": "Review 1"},
            {"url": "http://review2.com", "title": "Review 2"},
        ],
    }
    review_scraper.session.post.return_value = mock_response

    results = review_scraper._search_for_review_pages(
        "Test Movie", "http://moviedb.com/movie/test", 3
    )

    assert len(results) == 2
    assert results[0]["url"] == "http://review1.com"
    assert results[1]["url"] == "http://review2.com"

    review_scraper.session.post.assert_called_once_with(
        "https://api.firecrawl.dev/v1/search",
        headers=review_scraper.headers,
        json={
            "query": "Test Movie movie reviews",
            "limit": 3,
            "scrapeOptions": {"formats": ["markdown"]},
        },
    )


def test_search_for_review_pages_tv_query(review_scraper):
    mock_response = Mock()
    mock_response.json.return_value = {"success": True, "data": []}
    review_scraper.session.post.return_value = mock_response

    review_scraper._search_for_review_pages(
        "Test Show", "http://moviedb.com/tv-show/test", 3
    )

    review_scraper.session.post.assert_called_once()
    call_args = review_scraper.session.post.call_args
    assert call_args[1]["json"]["query"] == "Test Show TV series reviews"


def test_search_for_review_pages_api_error(review_scraper):
    review_scraper.session.post.side_effect = Exception("API Error")
    results = review_scraper._search_for_review_pages(
        "Test Movie", "http://moviedb.com/movie/test", 3
    )
    assert results == []


def test_search_for_review_pages_unexpected_response(review_scraper):
    mock_response = Mock()
    mock_response.json.return_value = {"unexpected": "format"}
    review_scraper.session.post.return_value = mock_response

    results = review_scraper._search_for_review_pages(
        "Test Movie", "http://moviedb.com/movie/test", 3
    )
    assert results == []


# --- Tests for _scrape_reviews_from_page ---
def test_scrape_reviews_from_page_success(review_scraper):
    mock_response = Mock()
    mock_response.json.return_value = {
        "success": True,
        "data": {
            "extract": [
                {
                    "reviewer_name": "Critic A",
                    "review_text": "Great!",
                    "original_score": "5/5",
                },
                {"review_text": "  Bad!  "},  # Missing name/score, needs stripping
            ]
        },
    }
    review_scraper.session.post.return_value = mock_response

    reviews = review_scraper._scrape_reviews_from_page(
        "http://review.com/page1", "Review Page 1", "Test Movie", 2
    )

    assert len(reviews) == 2
    assert reviews[0]["source_name"] == "Critic A"
    assert reviews[0]["review_text"] == "Great!"
    assert reviews[0]["original_score"] == "5/5"
    assert reviews[0]["review_url"] == "http://review.com/page1"

    assert reviews[1]["source_name"] == "review.com"  # Default from URL
    assert reviews[1]["review_text"] == "Bad!"
    assert reviews[1]["original_score"] is None
    assert reviews[1]["review_url"] == "http://review.com/page1"

    review_scraper.session.post.assert_called_once()
    call_args = review_scraper.session.post.call_args
    assert call_args[0][0] == "https://api.firecrawl.dev/v1/scrape"
    assert call_args[1]["json"]["url"] == "http://review.com/page1"
    assert call_args[1]["json"]["formats"] == ["extract"]
    assert call_args[1]["json"]["waitFor"] == 3000
    assert call_args[1]["json"]["onlyMainContent"] is True
    assert "extract" in call_args[1]["json"]


def test_scrape_reviews_from_page_max_reviews_respected(review_scraper):
    mock_response = Mock()
    mock_response.json.return_value = {
        "success": True,
        "data": {
            "extract": [
                {"review_text": "Review 1"},
                {"review_text": "Review 2"},
                {"review_text": "Review 3"},
            ]
        },
    }
    review_scraper.session.post.return_value = mock_response

    reviews = review_scraper._scrape_reviews_from_page(
        "http://review.com/page1", "Review Page 1", "Test Movie", 1
    )
    assert len(reviews) == 1
    assert reviews[0]["review_text"] == "Review 1"


def test_scrape_reviews_from_page_api_error(review_scraper):
    review_scraper.session.post.side_effect = Exception("Scrape API Error")
    reviews = review_scraper._scrape_reviews_from_page(
        "http://review.com/page1", "Review Page 1", "Test Movie", 1
    )
    assert reviews == []


def test_scrape_reviews_from_page_no_data(review_scraper):
    # Test empty extract
    mock_response = Mock()
    mock_response.json.return_value = {"success": True, "data": {"extract": []}}
    review_scraper.session.post.return_value = mock_response

    reviews = review_scraper._scrape_reviews_from_page(
        "http://review.com/page1", "Review Page 1", "Test Movie", 1
    )
    assert reviews == []

    # Test missing extract
    mock_response.json.return_value = {"success": True, "data": {}}
    reviews = review_scraper._scrape_reviews_from_page(
        "http://review.com/page1", "Review Page 1", "Test Movie", 1
    )
    assert reviews == []

    # Test failed response
    mock_response.json.return_value = {"success": False}
    reviews = review_scraper._scrape_reviews_from_page(
        "http://review.com/page1", "Review Page 1", "Test Movie", 1
    )
    assert reviews == []


def test_scrape_reviews_from_page_invalid_review_data(review_scraper):
    mock_response = Mock()
    mock_response.json.return_value = {
        "success": True,
        "data": {
            "extract": [
                {"some_other_key": "no review_text"},  # Missing review_text
                "not a dict",  # Invalid type
                {"review_text": "Valid review"},  # Valid
            ]
        },
    }
    review_scraper.session.post.return_value = mock_response

    reviews = review_scraper._scrape_reviews_from_page(
        "http://review.com/page1", "Review Page 1", "Test Movie", 3
    )
    assert len(reviews) == 1
    assert reviews[0]["review_text"] == "Valid review"


# --- Tests for fetch_reviews_for_item (method) ---
def test_fetch_reviews_for_item_success(review_scraper):
    # Mock search results
    with patch.object(
        review_scraper,
        "_search_for_review_pages",
        return_value=[
            {"url": "http://site1.com/rev", "title": "Site 1 Review"},
            {"url": "http://site2.com/rev", "title": "Site 2 Review"},
            {"url": "http://site3.com/rev", "title": "Site 3 Review"},
        ],
    ):
        # Mock scrape results
        with patch.object(
            review_scraper,
            "_scrape_reviews_from_page",
            side_effect=[
                [
                    {
                        "source_name": "Site 1",
                        "review_text": "Amazing!",
                        "review_url": "http://site1.com/rev",
                    }
                ],
                [
                    {
                        "source_name": "Site 2",
                        "review_text": "Good.",
                        "review_url": "http://site2.com/rev",
                    }
                ],
            ],
        ) as mock_scrape:
            reviews = review_scraper.fetch_reviews_for_item(
                "Test Movie",
                "http://moviedb.com/movie/test",
                max_search_results_to_process=2,
                max_reviews_per_site=1,
            )

            assert len(reviews) == 2
            assert reviews[0]["source_name"] == "Site 1"
            assert reviews[1]["source_name"] == "Site 2"

            assert mock_scrape.call_count == 2
            expected_calls = [
                call("http://site1.com/rev", "Site 1 Review", "Test Movie", 1),
                call("http://site2.com/rev", "Site 2 Review", "Test Movie", 1),
            ]
            mock_scrape.assert_has_calls(expected_calls)


def test_fetch_reviews_for_item_no_search_results(review_scraper):
    with patch.object(review_scraper, "_search_for_review_pages", return_value=[]):
        with patch.object(
            review_scraper, "_scrape_reviews_from_page"
        ) as mock_scrape:
            reviews = review_scraper.fetch_reviews_for_item(
                "Test Movie", "http://moviedb.com/movie/test"
            )
            assert reviews == []
            mock_scrape.assert_not_called()


def test_fetch_reviews_for_item_max_total_reviews_limit(review_scraper):
    review_scraper.max_total_reviews_per_item = 2  # Set limit

    with patch.object(
        review_scraper,
        "_search_for_review_pages",
        return_value=[
            {"url": "http://site1.com/rev", "title": "Site 1 Review"},
            {"url": "http://site2.com/rev", "title": "Site 2 Review"},
            {"url": "http://site3.com/rev", "title": "Site 3 Review"},
        ],
    ):
        with patch.object(
            review_scraper,
            "_scrape_reviews_from_page",
            side_effect=[
                [
                    {"source_name": "Site 1", "review_text": "Review 1.1"},
                    {"source_name": "Site 1", "review_text": "Review 1.2"},
                ],
                [{"source_name": "Site 2", "review_text": "Review 2.1"}],
            ],
        ) as mock_scrape:
            reviews = review_scraper.fetch_reviews_for_item(
                "Test Movie",
                "http://moviedb.com/movie/test",
                max_search_results_to_process=3,
                max_reviews_per_site=2,
            )

            assert len(reviews) == 2
            assert reviews[0]["review_text"] == "Review 1.1"
            assert reviews[1]["review_text"] == "Review 1.2"

            # Should stop after site1 since it reached the limit
            assert mock_scrape.call_count == 1


def test_fetch_reviews_for_item_search_result_missing_url(review_scraper):
    with patch.object(
        review_scraper,
        "_search_for_review_pages",
        return_value=[
            {"title": "Site 1 Review - No URL"},  # Missing URL
            {"url": "http://site2.com/rev", "title": "Site 2 Review"},
        ],
    ):
        with patch.object(
            review_scraper,
            "_scrape_reviews_from_page",
            return_value=[{"source_name": "Site 2", "review_text": "Good."}],
        ) as mock_scrape:
            reviews = review_scraper.fetch_reviews_for_item(
                "Test Movie",
                "http://moviedb.com/movie/test",
                max_search_results_to_process=2,
            )

            assert len(reviews) == 1
            assert reviews[0]["source_name"] == "Site 2"
            mock_scrape.assert_called_once_with(
                "http://site2.com/rev", "Site 2 Review", "Test Movie", 1
            )


# --- Tests for fetch_reviews_for_item (standalone function) ---
@patch("mlops.scripts.scraping.review_scraper.load_env_vars")
@patch("mlops.scripts.scraping.review_scraper.ReviewScraper")
def test_fetch_reviews_for_item_function_with_api_key(
    mock_review_scraper_class, mock_load_env_vars
):
    mock_scraper_instance = MagicMock()
    mock_scraper_instance.fetch_reviews_for_item.return_value = [
        {"review_text": "Test review"}
    ]
    mock_review_scraper_class.return_value = mock_scraper_instance

    # Test with provided API key
    result = fetch_reviews_for_item(
        "Test Movie",
        "http://test.com",
        max_search_results_to_process=2,
        max_reviews_per_site=1,
        firecrawl_api_key="provided-key",
    )

    mock_load_env_vars.assert_not_called()
    mock_review_scraper_class.assert_called_once_with(api_key="provided-key")
    mock_scraper_instance.fetch_reviews_for_item.assert_called_once_with(
        "Test Movie", "http://test.com", 2, 1
    )
    assert result == [{"review_text": "Test review"}]


@patch("mlops.scripts.scraping.review_scraper.load_env_vars")
@patch("mlops.scripts.scraping.review_scraper.ReviewScraper")
def test_fetch_reviews_for_item_function_without_api_key(
    mock_review_scraper_class, mock_load_env_vars
):
    mock_load_env_vars.return_value = "env-api-key"
    mock_scraper_instance = MagicMock()
    mock_scraper_instance.fetch_reviews_for_item.return_value = []
    mock_review_scraper_class.return_value = mock_scraper_instance

    # Test without provided API key
    result = fetch_reviews_for_item(
        "Test Movie",
        "http://test.com",
    )

    mock_load_env_vars.assert_called_once()
    mock_review_scraper_class.assert_called_once_with(api_key="env-api-key")
    mock_scraper_instance.fetch_reviews_for_item.assert_called_once_with(
        "Test Movie", "http://test.com", 3, 1
    )
    assert result == []