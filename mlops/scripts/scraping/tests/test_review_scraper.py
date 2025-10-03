import logging
from typing import Any, Dict
from unittest.mock import ANY, MagicMock, call, patch

import pytest
import requests

from mlops.scripts.scraping.review_scraper import (
    _create_firecrawl_session,
    _get_domain_name,
    _scrape_reviews_from_page,
    _search_for_review_pages,
    fetch_reviews_for_item,
)

logging.basicConfig(level=logging.INFO)


@pytest.fixture
def mock_session() -> MagicMock:
    session = MagicMock(name="FirecrawlSession")
    return session


# --- Tests for _get_domain_name ---
@pytest.mark.parametrize(
    "url, expected_domain",
    [
        ("http://www.example.com/path", "example.com"),
        ("https://sub.example.co.uk/another?query=1", "sub.example.co.uk"),
        ("ftp://example.com", "example.com"),
        ("www.noscheme.com", "noscheme.com"),
        ("justdomain.com", "justdomain.com"),
        ("", "Unknown Source"),
        ("http://", "Unknown Source"),
        ("invalid-url-format", "Unknown Source"),
    ],
)
def test_get_domain_name(url: str, expected_domain: str) -> None:
    assert _get_domain_name(url) == expected_domain


# --- Tests for _search_for_review_pages ---
def _configure_mock_response(mock_session: MagicMock, payload: Any) -> MagicMock:
    mock_response = MagicMock(name="Response")
    mock_response.json.return_value = payload
    mock_response.raise_for_status.return_value = None
    mock_session.post.return_value = mock_response
    return mock_response


def test_search_for_review_pages_success(mock_session: MagicMock) -> None:
    payload = {"data": [{"url": "http://review1.com", "title": "Review 1"}]}
    _configure_mock_response(mock_session, payload)

    results = _search_for_review_pages(
        "Test Movie", "http://moviedb.com/movie/test", 3, session=mock_session
    )

    assert len(results) == 1
    assert results[0]["url"] == "http://review1.com"
    mock_session.post.assert_called_once_with(
        "https://api.firecrawl.dev/v1/search",
        json={"query": "Test Movie movie reviews", "limit": 3},
        timeout=30,
    )


def test_search_for_review_pages_tv_query(mock_session: MagicMock) -> None:
    _configure_mock_response(mock_session, [])
    _search_for_review_pages(
        "Test Show", "http://moviedb.com/tv-show/test", 2, session=mock_session
    )
    mock_session.post.assert_called_once_with(
        "https://api.firecrawl.dev/v1/search",
        json={"query": "Test Show TV series reviews", "limit": 2},
        timeout=30,
    )


def test_search_for_review_pages_various_response_formats(mock_session: MagicMock) -> None:
    # List response
    _configure_mock_response(
        mock_session, [{"url": "http://review1.com", "title": "Review 1"}]
    )
    results = _search_for_review_pages(
        "Test Movie", "http://moviedb.com/movie/test", 3, session=mock_session
    )
    assert len(results) == 1

    # Dict with "results" key
    mock_session.post.reset_mock()
    _configure_mock_response(
        mock_session, {"results": [{"url": "http://review2.com", "title": "Review 2"}]}
    )
    results = _search_for_review_pages(
        "Test Movie", "http://moviedb.com/movie/test", 3, session=mock_session
    )
    assert len(results) == 1
    assert results[0]["url"] == "http://review2.com"

    # Dict with nested data
    mock_session.post.reset_mock()
    _configure_mock_response(
        mock_session,
        {"data": {"items": [{"url": "http://review3.com", "title": "Review 3"}]}},
    )
    results = _search_for_review_pages(
        "Test Movie", "http://moviedb.com/movie/test", 3, session=mock_session
    )
    assert len(results) == 1
    assert results[0]["url"] == "http://review3.com"

    # Unexpected format
    mock_session.post.reset_mock()
    _configure_mock_response(mock_session, {"unexpected": "format"})
    results = _search_for_review_pages(
        "Test Movie", "http://moviedb.com/movie/test", 3, session=mock_session
    )
    assert results == []


def test_search_for_review_pages_api_error(mock_session: MagicMock) -> None:
    mock_session.post.side_effect = requests.RequestException("API Error")
    results = _search_for_review_pages(
        "Test Movie", "http://moviedb.com/movie/test", 3, session=mock_session
    )
    assert results == []


# --- Tests for _scrape_reviews_from_page ---
def _configure_scrape_response(mock_session: MagicMock, payload: Any) -> MagicMock:
    mock_response = MagicMock(name="ScrapeResponse")
    mock_response.json.return_value = payload
    mock_response.raise_for_status.return_value = None
    mock_session.post.return_value = mock_response
    return mock_response


def test_scrape_reviews_from_page_success(mock_session: MagicMock) -> None:
    payload = {
        "data": {
            "extract": {
                "data": [
                    {
                        "reviewer_name": "Critic A",
                        "review_text": "Great!",
                        "original_score": "5/5",
                    },
                    {"review_text": "  Bad!  "},
                ]
            }
        }
    }
    _configure_scrape_response(mock_session, payload)
    prompt = "Extract up to {max_reviews_per_site} reviews."
    schema: Dict[str, Any] = {"type": "array"}

    reviews = _scrape_reviews_from_page(
        "http://review.com/page1",
        "Review Page 1",
        "Test Movie",
        2,
        prompt,
        schema,
        session=mock_session,
    )

    assert len(reviews) == 2
    assert reviews[0]["source_name"] == "Critic A"
    assert reviews[0]["review_text"] == "Great!"
    assert reviews[0]["original_score"] == "5/5"
    assert reviews[0]["review_url"] == "http://review.com/page1"

    assert reviews[1]["source_name"] == "review.com"
    assert reviews[1]["review_text"] == "Bad!"
    assert reviews[1]["original_score"] is None
    assert reviews[1]["review_url"] == "http://review.com/page1"

    mock_session.post.assert_called_once()
    called_kwargs = mock_session.post.call_args.kwargs
    assert called_kwargs["json"]["url"] == "http://review.com/page1"
    assert called_kwargs["json"]["extract"]["prompt"] == "Extract up to 2 reviews."
    assert called_kwargs["json"]["extract"]["schema"] == schema


def test_scrape_reviews_from_page_max_reviews_respected(mock_session: MagicMock) -> None:
    payload = {
        "data": {
            "extract": {
                "data": [
                    {"review_text": "Review 1"},
                    {"review_text": "Review 2"},
                    {"review_text": "Review 3"},
                ]
            }
        }
    }
    _configure_scrape_response(mock_session, payload)

    reviews = _scrape_reviews_from_page(
        "http://review.com/page1",
        "Review Page 1",
        "Test Movie",
        1,
        "Prompt",
        {},
        session=mock_session,
    )

    assert len(reviews) == 1
    assert reviews[0]["review_text"] == "Review 1"


def test_scrape_reviews_from_page_api_error(mock_session: MagicMock) -> None:
    mock_session.post.side_effect = requests.RequestException("Scrape error")
    reviews = _scrape_reviews_from_page(
        "http://review.com/page1",
        "Review Page 1",
        "Test Movie",
        1,
        "Prompt",
        {},
        session=mock_session,
    )
    assert reviews == []


def test_scrape_reviews_from_page_no_data(mock_session: MagicMock) -> None:
    for payload in [
        {"data": {"extract": {"data": []}}},
        {"data": {"extract": None}},
        {},
    ]:
        _configure_scrape_response(mock_session, payload)
        reviews = _scrape_reviews_from_page(
            "http://review.com/page1",
            "Review Page 1",
            "Test Movie",
            1,
            "Prompt",
            {},
            session=mock_session,
        )
        assert reviews == []


def test_scrape_reviews_from_page_invalid_review_data(mock_session: MagicMock) -> None:
    payload = {
        "data": {
            "extract": {
                "data": [
                    {"some_other_key": "no review_text"},
                    "not a dict",
                ]
            }
        }
    }
    _configure_scrape_response(mock_session, payload)

    reviews = _scrape_reviews_from_page(
        "http://review.com/page1",
        "Review Page 1",
        "Test Movie",
        2,
        "Prompt",
        {},
        session=mock_session,
    )
    assert len(reviews) == 0


# --- Tests for fetch_reviews_for_item ---
@patch("mlops.scripts.scraping.review_scraper._create_firecrawl_session")
@patch("mlops.scripts.scraping.review_scraper._scrape_reviews_from_page")
@patch("mlops.scripts.scraping.review_scraper._search_for_review_pages")
def test_fetch_reviews_for_item_success(
    mock_search: MagicMock,
    mock_scrape: MagicMock,
    mock_create_session: MagicMock,
    mock_load_config_reviews: None,
) -> None:
    mock_session_instance = MagicMock(name="CreatedSession")
    mock_create_session.return_value = mock_session_instance
    mock_search.return_value = [
        {"url": "http://site1.com/rev", "title": "Site 1 Review"},
        {"url": "http://site2.com/rev", "title": "Site 2 Review"},
        {"url": "http://site3.com/rev", "title": "Site 3 Review"},
    ]
    mock_scrape.side_effect = [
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
    ]

    reviews = fetch_reviews_for_item(
        "Test Movie",
        "http://moviedb.com/movie/test",
        max_search_results_to_process=2,
        max_reviews_per_site=1,
        firecrawl_api_key="test-key",
    )

    assert len(reviews) == 2
    assert reviews[0]["source_name"] == "Site 1"
    assert reviews[1]["source_name"] == "Site 2"

    mock_create_session.assert_called_once_with("test-key")
    mock_search.assert_called_once_with(
        "Test Movie", "http://moviedb.com/movie/test", 3, session=mock_session_instance
    )

    expected_calls = [
        call(
            "http://site1.com/rev",
            "Site 1 Review",
            "Test Movie",
            1,
            ANY,
            ANY,
            session=mock_session_instance,
        ),
        call(
            "http://site2.com/rev",
            "Site 2 Review",
            "Test Movie",
            1,
            ANY,
            ANY,
            session=mock_session_instance,
        ),
    ]
    assert mock_scrape.call_args_list == expected_calls


@patch("mlops.scripts.scraping.review_scraper._create_firecrawl_session")
@patch("mlops.scripts.scraping.review_scraper._scrape_reviews_from_page")
@patch("mlops.scripts.scraping.review_scraper._search_for_review_pages")
def test_fetch_reviews_for_item_no_search_results(
    mock_search: MagicMock,
    mock_scrape: MagicMock,
    mock_create_session: MagicMock,
    mock_load_config_reviews: None,
) -> None:
    mock_create_session.return_value = MagicMock(name="CreatedSession")
    mock_search.return_value = []

    reviews = fetch_reviews_for_item(
        "Test Movie",
        "http://moviedb.com/movie/test",
        firecrawl_api_key="test-key",
    )

    assert reviews == []
    mock_scrape.assert_not_called()


@patch("mlops.scripts.scraping.review_scraper._create_firecrawl_session")
@patch("mlops.scripts.scraping.review_scraper._scrape_reviews_from_page")
@patch("mlops.scripts.scraping.review_scraper._search_for_review_pages")
def test_fetch_reviews_for_item_no_reviews_scraped(
    mock_search: MagicMock,
    mock_scrape: MagicMock,
    mock_create_session: MagicMock,
    mock_load_config_reviews: None,
) -> None:
    mock_create_session.return_value = MagicMock(name="CreatedSession")
    mock_search.return_value = [
        {"url": "http://site1.com/rev", "title": "Site 1 Review"}
    ]
    mock_scrape.return_value = []

    reviews = fetch_reviews_for_item(
        "Test Movie",
        "http://moviedb.com/movie/test",
        max_search_results_to_process=1,
        firecrawl_api_key="test-key",
    )

    assert reviews == []
    mock_scrape.assert_called_once()


@patch("mlops.scripts.scraping.review_scraper._create_firecrawl_session")
@patch("mlops.scripts.scraping.review_scraper._scrape_reviews_from_page")
@patch("mlops.scripts.scraping.review_scraper._search_for_review_pages")
def test_fetch_reviews_for_item_max_total_reviews_limit(
    mock_search: MagicMock,
    mock_scrape: MagicMock,
    mock_create_session: MagicMock,
    mock_load_config_reviews: None,
) -> None:
    mock_session_instance = MagicMock(name="CreatedSession")
    mock_create_session.return_value = mock_session_instance
    mock_search.return_value = [
        {"url": "http://site1.com/rev", "title": "Site 1 Review"},
        {"url": "http://site2.com/rev", "title": "Site 2 Review"},
        {"url": "http://site3.com/rev", "title": "Site 3 Review"},
    ]
    mock_scrape.side_effect = [
        [
            {"source_name": "Site 1", "review_text": "Review 1.1"},
            {"source_name": "Site 1", "review_text": "Review 1.2"},
        ],
        [{"source_name": "Site 2", "review_text": "Review 2.1"}],
    ]

    reviews = fetch_reviews_for_item(
        "Test Movie",
        "http://moviedb.com/movie/test",
        max_search_results_to_process=3,
        max_reviews_per_site=2,
        firecrawl_api_key="test-key",
    )

    assert len(reviews) == 2
    assert reviews[0]["review_text"] == "Review 1.1"
    assert reviews[1]["review_text"] == "Review 1.2"

    mock_scrape.assert_any_call(
        "http://site1.com/rev",
        "Site 1 Review",
        "Test Movie",
        2,
        ANY,
        ANY,
        session=mock_session_instance,
    )


def test_fetch_reviews_for_item_missing_api_key(mock_load_config_reviews: None) -> None:
    with pytest.raises(ValueError):
        fetch_reviews_for_item(
            "Test Movie",
            "http://moviedb.com/movie/test",
        )


@pytest.fixture
def mock_load_config_reviews() -> Any:
    with patch("mlops.scripts.scraping.review_scraper.load_config") as mock_load_conf:
        mock_load_conf.return_value = {
            "scraping": {
                "review_search_limit": 3,
                "max_total_reviews_per_item": 2,
            }
        }
        yield mock_load_conf


def test_create_firecrawl_session_headers() -> None:
    session = _create_firecrawl_session("test-key", max_retries=1)
    assert session.headers["Authorization"] == "Bearer test-key"
    assert session.headers["Content-Type"] == "application/json"
    session.close()
