import json
import unittest
from unittest.mock import Mock, patch

from imdb_list_generator.api import create_app
from imdb_list_generator.cache import CacheNotReadyError, ScrapeCache


class IMDbApiTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def test_root_reports_service_is_up(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "up"})

    def test_healthcheck_reports_api_and_scraper(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {
                "status": "healthy",
                "checks": {"api": "ok", "scraper": "available"},
            },
        )

    def test_healthcheck_reports_background_cache_refresh_failure(self):
        cache = ScrapeCache(
            ["https://www.imdb.com/list/ls123456789/"],
            "/tmp/imdb-health-test-cache",
            6,
            scraper=Mock(
                side_effect=RuntimeError(
                    "SessionNotCreatedException: chrome not reachable"
                )
            ),
        )
        with (
            patch.object(cache, "start"),
            patch(
                "imdb_list_generator.api.create_cache_from_environment",
                return_value=cache,
            ),
            self.assertLogs("imdb_list_generator.cache", level="ERROR"),
        ):
            cache.refresh_once()
            app = create_app()

        response = app.test_client().get("/health")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()["status"], "unhealthy")
        self.assertEqual(response.get_json()["checks"]["cache"], "unhealthy")
        self.assertEqual(
            response.get_json()["cache_refresh_errors"],
            ["RuntimeError: SessionNotCreatedException: chrome not reachable"],
        )

    @patch("imdb_list_generator.api.scrape_imdb_list")
    def test_scrape_endpoint_returns_scraped_json(self, scrape):
        expected = [{"title": "Sample", "imdb_id": "tt1234567"}]
        scrape.return_value = json.dumps(expected)

        response = self.client.post(
            "/api/scrape",
            json={"url": "https://www.imdb.com/list/ls123456789/"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), expected)
        scrape.assert_called_once_with("https://www.imdb.com/list/ls123456789/")

    @patch("imdb_list_generator.api.scrape_imdb_list")
    def test_browser_scrape_endpoint_returns_scraped_json(self, scrape):
        expected = [{"title": "Sample", "imdb_id": "tt1234567"}]
        scrape.return_value = json.dumps(expected)

        response = self.client.get(
            "/api/scrape",
            query_string={
                "url": "https://www.imdb.com/user/p.ug53yeky7gegylcric634z6yta/watchlist"
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), expected)
        scrape.assert_called_once_with(
            "https://www.imdb.com/user/p.ug53yeky7gegylcric634z6yta/watchlist"
        )

    @patch("imdb_list_generator.api.create_cache_from_environment")
    @patch("imdb_list_generator.api.scrape_imdb_list")
    def test_configured_url_is_served_from_cache(self, scrape, create_cache):
        url = "https://www.imdb.com/list/ls123456789/"
        cache = create_cache.return_value
        cache.is_configured.return_value = True
        expected = [{"title": "Cached", "imdb_id": "tt1234567"}]
        cache.load.return_value = expected
        app = create_app()

        response = app.test_client().get("/api/scrape", query_string={"url": url})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), expected)
        cache.load.assert_called_once_with(url)
        scrape.assert_not_called()
        cache.start.assert_called_once()

    @patch("imdb_list_generator.api.create_cache_from_environment")
    def test_configured_url_without_initial_cache_returns_service_unavailable(
        self, create_cache
    ):
        cache = create_cache.return_value
        cache.is_configured.return_value = True
        cache.load.side_effect = CacheNotReadyError(
            "No cached results are available for this URL yet."
        )
        app = create_app()

        response = app.test_client().get(
            "/api/scrape",
            query_string={"url": "https://www.imdb.com/list/ls123456789/"},
        )

        self.assertEqual(response.status_code, 503)
        self.assertIn("cached results", response.get_json()["error"])

    @patch("imdb_list_generator.api.create_cache_from_environment")
    def test_refresh_endpoint_refreshes_cache_and_returns_fresh_entries(
        self, create_cache
    ):
        url = "https://www.imdb.com/list/ls123456789/"
        expected = [{"title": "Fresh", "imdb_id": "tt1234567"}]
        cache = create_cache.return_value
        cache.refresh.return_value = expected
        app = create_app()

        response = app.test_client().post("/api/refresh", json={"url": url})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), expected)
        cache.refresh.assert_called_once_with(url)
        cache.start.assert_called_once()

    @patch("imdb_list_generator.api.create_cache_from_environment")
    def test_get_refresh_endpoint_refreshes_one_url(self, create_cache):
        url = "https://www.imdb.com/list/ls123456789/"
        expected = [{"title": "Fresh", "imdb_id": "tt1234567"}]
        cache = create_cache.return_value
        cache.refresh.return_value = expected
        app = create_app()

        response = app.test_client().get("/api/refresh", query_string={"url": url})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), expected)
        cache.refresh.assert_called_once_with(url)

    @patch("imdb_list_generator.api.create_cache_from_environment")
    def test_get_refresh_endpoint_without_url_refreshes_all_configured_urls(
        self, create_cache
    ):
        urls = [
            "https://www.imdb.com/list/ls123456789/",
            "https://www.imdb.com/list/ls987654321/",
        ]
        cache = create_cache.return_value
        cache.urls = urls
        cache.refresh.side_effect = [[{"title": "One"}], [{"title": "Two"}]]
        app = create_app()

        response = app.test_client().get("/api/refresh")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {urls[0]: [{"title": "One"}], urls[1]: [{"title": "Two"}]},
        )
        self.assertEqual(
            cache.refresh.call_args_list, [((urls[0],),), ((urls[1],),)]
        )

    @patch("imdb_list_generator.api.create_cache_from_environment")
    def test_get_refresh_endpoint_attempts_all_urls_when_one_fails(self, create_cache):
        urls = [
            "https://www.imdb.com/list/ls123456789/",
            "https://www.imdb.com/list/ls987654321/",
        ]
        cache = create_cache.return_value
        cache.urls = urls
        cache.refresh.side_effect = [
            RuntimeError("IMDb is unavailable"),
            [{"title": "Two"}],
        ]
        app = create_app()

        response = app.test_client().get("/api/refresh")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.get_json()["failures"],
            {urls[0]: "IMDb is unavailable"},
        )
        self.assertEqual(cache.refresh.call_count, len(urls))

    @patch("imdb_list_generator.api.create_cache_from_environment")
    def test_refresh_endpoint_requires_json_url(self, create_cache):
        app = create_app()
        client = app.test_client()

        for payload in ({}, {"url": 42}, {"other": "value"}):
            with self.subTest(payload=payload):
                response = client.post("/api/refresh", json=payload)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.get_json())

    @patch("imdb_list_generator.api.create_cache_from_environment", return_value=None)
    def test_refresh_endpoint_returns_unavailable_without_configured_cache(
        self, _create_cache
    ):
        response = (
            create_app()
            .test_client()
            .post(
                "/api/refresh", json={"url": "https://www.imdb.com/list/ls123456789/"}
            )
        )

        self.assertEqual(response.status_code, 503)
        self.assertIn("configured for caching", response.get_json()["error"])

    @patch("imdb_list_generator.api.create_cache_from_environment")
    def test_refresh_endpoint_returns_bad_request_for_unconfigured_url(
        self, create_cache
    ):
        cache = create_cache.return_value
        cache.refresh.side_effect = ValueError("URL is not configured for caching.")

        response = (
            create_app()
            .test_client()
            .post(
                "/api/refresh", json={"url": "https://www.imdb.com/list/ls123456789/"}
            )
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json(), {"error": "URL is not configured for caching."}
        )

    @patch("imdb_list_generator.api.create_cache_from_environment")
    def test_refresh_endpoint_returns_bad_gateway_when_refresh_fails(
        self, create_cache
    ):
        cache = create_cache.return_value
        cache.refresh.side_effect = RuntimeError("IMDb is unavailable")

        response = (
            create_app()
            .test_client()
            .post(
                "/api/refresh", json={"url": "https://www.imdb.com/list/ls123456789/"}
            )
        )

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.get_json(), {"error": "IMDb is unavailable"})

    def test_browser_scrape_endpoint_requires_url(self):
        response = self.client.get("/api/scrape")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json(), {"error": "IMDb list URL is required."})

    @patch("imdb_list_generator.api.scrape_imdb_list")
    def test_browser_tv_series_endpoint_returns_only_items_with_tvdb_ids(self, scrape):
        scraped_items = [
            {"title": "Series", "imdb_id": "tt1111111", "tvdb_id": 12345},
            {"title": "Another series", "imdb_id": "tt2222222", "tvdb_id": "67890"},
        ]
        scrape.return_value = json.dumps(
            [
                *scraped_items[:1],
                {"title": "Movie", "imdb_id": "tt3333333"},
                {"title": "Unmatched series", "imdb_id": "tt4444444", "tvdb_id": None},
                scraped_items[1],
            ]
        )
        expected = [
            {"TvdbId": 12345, "Title": "Series"},
            {"TvdbId": "67890", "Title": "Another series"},
        ]

        response = self.client.get(
            "/api/scrapetvseries",
            query_string={"url": "https://www.imdb.com/list/ls123456789/"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), expected)
        self.assertEqual(set(response.get_json()[0]), {"TvdbId", "Title"})
        scrape.assert_called_once_with("https://www.imdb.com/list/ls123456789/")

    def test_browser_tv_series_endpoint_requires_url(self):
        response = self.client.get("/api/scrapetvseries")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json(), {"error": "IMDb list URL is required."})

    def test_scrape_endpoint_requires_json_url(self):
        for payload in ({}, {"url": 42}, {"other": "value"}):
            with self.subTest(payload=payload):
                response = self.client.post("/api/scrape", json=payload)

                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.get_json())

    @patch("imdb_list_generator.api.scrape_imdb_list")
    def test_scrape_endpoint_returns_bad_request_for_invalid_url(self, scrape):
        scrape.side_effect = ValueError("URL must be an IMDb list")

        response = self.client.post("/api/scrape", json={"url": "https://example.com"})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json(), {"error": "URL must be an IMDb list"})

    @patch("imdb_list_generator.api.scrape_imdb_list")
    def test_scrape_endpoint_returns_bad_gateway_when_scraping_fails(self, scrape):
        scrape.side_effect = RuntimeError("IMDb is unavailable")

        response = self.client.post(
            "/api/scrape", json={"url": "https://www.imdb.com/list/ls123456789/"}
        )

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.get_json(), {"error": "IMDb is unavailable"})


if __name__ == "__main__":
    unittest.main()
