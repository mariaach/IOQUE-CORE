from datetime import datetime, time, timedelta

from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from rest_framework import status

from .models import Visit, Visitor
from .services import (
    get_visitor_stats,
    hash_visitor_token,
    invalidate_stats_cache,
    record_visit,
)

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)
BOT_UA = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"


class VisitorTrackingTests(TestCase):
    def setUp(self):
        cache.clear()

    def _visit(self, client):
        return client.get("/", HTTP_USER_AGENT=BROWSER_UA)

    def test_first_visit_is_recorded_and_sets_anonymous_cookie(self):
        client = Client()
        response = self._visit(client)

        self.assertEqual(response.status_code, 200)
        self.assertIn("ioque_vid", response.cookies)
        self.assertEqual(Visitor.objects.count(), 1)
        self.assertEqual(Visit.objects.count(), 1)

        visitor = Visitor.objects.get()
        token = response.cookies["ioque_vid"].value
        self.assertEqual(visitor.visitor_hash, hash_visitor_token(token))
        self.assertNotEqual(visitor.visitor_hash, token)
        self.assertEqual(len(visitor.visitor_hash), 64)

    def test_reloading_same_session_does_not_create_duplicate_visits(self):
        client = Client()
        self._visit(client)
        self._visit(client)
        self._visit(client)

        self.assertEqual(Visitor.objects.count(), 1)
        self.assertEqual(Visit.objects.count(), 1)

    def test_different_visitors_create_different_visits(self):
        self._visit(Client())
        self._visit(Client())

        self.assertEqual(Visitor.objects.count(), 2)
        self.assertEqual(Visit.objects.count(), 2)

    def test_known_bots_are_ignored(self):
        response = Client().get("/", HTTP_USER_AGENT=BOT_UA)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("ioque_vid", response.cookies)
        self.assertEqual(Visitor.objects.count(), 0)
        self.assertEqual(Visit.objects.count(), 0)

    def test_empty_user_agent_is_treated_as_bot(self):
        client = Client()
        response = client.get("/", HTTP_USER_AGENT="")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Visit.objects.count(), 0)

    def test_new_visit_after_session_timeout(self):
        visitor_hash = hash_visitor_token("a" * 32)
        self.assertTrue(record_visit(visitor_hash))
        Visit.objects.update(last_seen=timezone.now() - timedelta(minutes=31))

        self.assertTrue(record_visit(visitor_hash))
        self.assertEqual(Visit.objects.count(), 2)

    def test_stats_endpoint_returns_real_values(self):
        client = Client()
        self._visit(client)

        response = client.get(
            "/api/analytics/visitors/",
            HTTP_USER_AGENT=BROWSER_UA,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_visits"], 1)
        self.assertEqual(response.data["today_visits"], 1)
        self.assertEqual(response.data["online_visitors"], 1)
        self.assertEqual(response.data["countries_count"], 0)
        self.assertEqual(response.data["top_countries"], [])
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_stats_endpoint_is_read_only(self):
        response = self.client.post(
            "/api/analytics/visitors/",
            HTTP_USER_AGENT=BROWSER_UA,
        )
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_today_visits_respect_configured_timezone(self):
        visitor = Visitor.objects.create(visitor_hash="b" * 64)
        now = timezone.localtime()
        today_at_noon = timezone.make_aware(
            datetime.combine(now.date(), time(12, 0)),
            timezone.get_current_timezone(),
        )
        yesterday_at_noon = today_at_noon - timedelta(days=1)
        Visit.objects.create(
            visitor=visitor,
            started_at=today_at_noon,
            last_seen=now,
        )
        Visit.objects.create(
            visitor=visitor,
            started_at=yesterday_at_noon,
            last_seen=yesterday_at_noon,
        )
        invalidate_stats_cache()

        stats = get_visitor_stats(use_cache=False)

        self.assertEqual(stats["total_visits"], 2)
        self.assertEqual(stats["today_visits"], 1)

    def test_online_visitors_only_counts_recent_activity(self):
        now = timezone.now()
        Visitor.objects.create(visitor_hash="c" * 64, last_seen=now)
        Visitor.objects.create(
            visitor_hash="d" * 64,
            last_seen=now - timedelta(minutes=6),
        )
        invalidate_stats_cache()

        stats = get_visitor_stats(use_cache=False)

        self.assertEqual(stats["online_visitors"], 1)


class CountryTrackingTests(TestCase):
    def setUp(self):
        cache.clear()

    def _visit(self, client, **extra):
        return client.get("/", HTTP_USER_AGENT=BROWSER_UA, **extra)

    @override_settings(ANALYTICS_TRUSTED_PROXIES=["127.0.0.1/32"])
    def test_country_from_trusted_proxy_is_saved(self):
        self._visit(
            Client(),
            HTTP_CF_IPCOUNTRY="co",
            HTTP_X_REAL_IP="127.0.0.1",
        )

        self.assertEqual(Visit.objects.get().country, "CO")

    def test_local_reverse_proxy_is_trusted_by_default(self):
        self._visit(
            Client(),
            HTTP_CF_IPCOUNTRY="CO",
            HTTP_X_REAL_IP="172.18.0.1",
        )

        self.assertEqual(Visit.objects.get().country, "CO")

    def test_country_from_untrusted_peer_is_ignored(self):
        self._visit(
            Client(),
            HTTP_CF_IPCOUNTRY="CO",
            HTTP_X_REAL_IP="203.0.113.9",
        )

        self.assertEqual(Visit.objects.get().country, "UNKNOWN")

    @override_settings(ANALYTICS_TRUSTED_PROXIES=["127.0.0.1/32"])
    def test_invalid_or_special_country_codes_become_unknown(self):
        self._visit(
            Client(),
            HTTP_CF_IPCOUNTRY="XX",
            HTTP_X_REAL_IP="127.0.0.1",
        )
        self._visit(
            Client(),
            HTTP_CF_IPCOUNTRY="T1",
            HTTP_X_REAL_IP="127.0.0.1",
        )

        self.assertEqual(Visit.objects.filter(country="UNKNOWN").count(), 2)

    @override_settings(ANALYTICS_TRUSTED_PROXIES=["127.0.0.1/32"])
    def test_existing_unknown_session_is_completed_with_country(self):
        client = Client()
        self._visit(client, HTTP_X_REAL_IP="127.0.0.1")
        first = Visit.objects.get()
        self.assertEqual(first.country, "UNKNOWN")

        self._visit(
            client,
            HTTP_CF_IPCOUNTRY="US",
            HTTP_X_REAL_IP="127.0.0.1",
        )

        first.refresh_from_db()
        self.assertEqual(first.country, "US")
        self.assertEqual(Visit.objects.count(), 1)


class TopCountriesTests(TestCase):
    def setUp(self):
        cache.clear()

    def _create_visits(self, country, count, prefix):
        for index in range(count):
            token = f"{prefix}{index}".ljust(32, "0")
            record_visit(hash_visitor_token(token), country)

    def test_top_countries_are_ordered_and_exclude_unknown(self):
        self._create_visits("CO", 3, "a")
        self._create_visits("US", 2, "b")
        self._create_visits("MX", 1, "c")
        self._create_visits("UNKNOWN", 4, "d")

        stats = get_visitor_stats(use_cache=False)

        self.assertEqual(stats["total_visits"], 10)
        self.assertEqual(stats["countries_count"], 3)

        top = stats["top_countries"]
        self.assertEqual([item["code"] for item in top], ["CO", "US", "MX"])
        self.assertEqual([item["visits"] for item in top], [3, 2, 1])
        self.assertEqual(
            [item["percentage"] for item in top],
            [50.0, 33.33, 16.67],
        )
        self.assertNotIn("UNKNOWN", [item["code"] for item in top])
        self.assertEqual(top[0]["name"], "Colombia")

    def test_top_countries_are_limited_to_five(self):
        for index, country in enumerate(["CO", "US", "MX", "ES", "CL", "AR"]):
            self._create_visits(country, 1, str(index))

        stats = get_visitor_stats(use_cache=False)

        self.assertEqual(len(stats["top_countries"]), 5)
        self.assertEqual(stats["countries_count"], 6)

    def test_api_keeps_existing_fields_and_adds_countries(self):
        self._create_visits("CO", 2, "e")

        response = self.client.get(
            "/api/analytics/visitors/",
            HTTP_USER_AGENT=BROWSER_UA,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        self.assertEqual(payload["total_visits"], 2)
        self.assertEqual(payload["today_visits"], 2)
        self.assertIn("online_visitors", payload)
        self.assertEqual(payload["countries_count"], 1)
        self.assertEqual(payload["top_countries"][0]["code"], "CO")
        self.assertEqual(payload["top_countries"][0]["visits"], 2)
        self.assertEqual(payload["top_countries"][0]["percentage"], 100.0)
        self.assertEqual(payload["top_countries"][0]["name"], "Colombia")
