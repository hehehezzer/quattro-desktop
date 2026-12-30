"""Conservative lyrics normalization, matching, cache, and failure behavior."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
from unittest import mock

SRC = Path(__file__).parents[1] / "src"


def load_script():
    loader = importlib.machinery.SourceFileLoader("quattro_lyrics", str(SRC / "quattro-lyrics"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


lyrics = load_script()


class LyricsTests(unittest.TestCase):
    def record(self, **changes):
        value = {
            "id": 42,
            "trackName": "Café Song (Live)",
            "artistName": "Artist One & Artist Two",
            "albumName": "Concert",
            "duration": 180.0,
            "instrumental": False,
            "plainLyrics": "First\nSecond",
            "syncedLyrics": "[00:01.20] First\n[00:04.005][00:05.50] Second",
        }
        value.update(changes)
        return value

    def test_lrc_parser_normalizes_sorts_and_supports_multiple_timestamps(self):
        parsed = lyrics.parse_lrc("[ar:Someone]\n[00:04.005][00:05.5] Later\r\n[00:01.20] First\n[00:03.00]   ")
        self.assertEqual(parsed, [
            {"timestampMs": 1200, "text": "First"},
            {"timestampMs": 4005, "text": "Later"},
            {"timestampMs": 5500, "text": "Later"},
        ])
        self.assertEqual(lyrics.active_line_index(parsed, 0), -1)
        self.assertEqual(lyrics.active_line_index(parsed, 1200), 0)
        self.assertEqual(lyrics.active_line_index(parsed, 5499), 1)
        self.assertEqual(lyrics.active_line_index(parsed, 9000), 2)

    def test_matching_is_unicode_aware_but_keeps_versions_and_duration_strict(self):
        record = self.record()
        self.assertTrue(lyrics.record_matches(record, "Café Song (Live)", "Artist Two, Artist One", 181.9))
        self.assertFalse(lyrics.record_matches(record, "Café Song", "Artist Two, Artist One", 180))
        self.assertFalse(lyrics.record_matches(record, "Café Song (Live)", "Different Artist", 180))
        self.assertFalse(lyrics.record_matches(record, "Café Song (Live)", "Artist Two, Artist One", 182.2))

    def test_provider_data_is_normalized_and_malformed_sync_falls_back_to_plain(self):
        key = lyrics.track_identity("Title", "Artist", 10)
        synced = lyrics.normalize_record(self.record(), key)
        self.assertEqual(synced["state"], "synced")
        self.assertEqual(synced["lines"][0], {"timestampMs": 1200, "text": "First"})
        self.assertNotIn("syncedLyrics", synced)
        plain = lyrics.normalize_record(self.record(syncedLyrics="not lrc"), key)
        self.assertEqual(plain["state"], "plain")
        self.assertEqual(plain["plainText"], "First\nSecond")
        instrumental = lyrics.normalize_record(self.record(instrumental=True), key)
        self.assertEqual(instrumental["state"], "instrumental")
        self.assertEqual(instrumental["lines"], [])

    def test_conservative_selection_rejects_wrong_results_and_prefers_album_sync(self):
        plain = self.record(id=1, syncedLyrics="", albumName="Other")
        synced = self.record(id=2)
        wrong = self.record(id=3, trackName="Café Song")
        selected = lyrics.select_record([wrong, plain, synced], "Café Song (Live)", "Artist One and Artist Two", "Concert", 180)
        self.assertEqual(selected["id"], 2)
        self.assertIsNone(lyrics.select_record([wrong], "Café Song (Live)", "Artist One and Artist Two", "Concert", 180))

    def test_positive_and_negative_cache_avoid_repeat_provider_requests_and_expire(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = []

            def provider(*args):
                calls.append(args)
                return self.record()

            first = lyrics.lookup("Café Song (Live)", "Artist One & Artist Two", "Concert", 180, root=root, now=1000, provider=provider)
            second = lyrics.lookup("Café Song (Live)", "Artist One & Artist Two", "Concert", 180, root=root, now=1001, provider=provider)
            self.assertEqual(first["state"], "synced")
            self.assertFalse(first["cached"])
            self.assertTrue(second["cached"])
            self.assertEqual(len(calls), 1)
            self.assertEqual(next(root.glob("*.json")).stat().st_mode & 0o777, 0o600)

            misses = []
            missing = lambda *args: misses.append(args) or []
            self.assertEqual(lyrics.lookup("Missing", "Nobody", duration=90, root=root, now=2000, provider=missing)["state"], "unavailable")
            self.assertTrue(lyrics.lookup("Missing", "Nobody", duration=90, root=root, now=2001, provider=missing)["cached"])
            self.assertEqual(len(misses), 1)
            self.assertFalse(lyrics.lookup("Missing", "Nobody", duration=90, root=root, now=2000 + lyrics.NEGATIVE_TTL + 1, provider=missing)["cached"])
            self.assertEqual(len(misses), 2)

    def test_rate_limit_is_persisted_and_suppresses_followup_network_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = 0

            def limited(*args):
                nonlocal calls
                calls += 1
                raise urllib.error.HTTPError("https://lrclib.net/api/get", 429, "limited", {"Retry-After": "120"}, None)

            first = lyrics.lookup("Song", "Artist", duration=100, root=root, now=500, provider=limited)
            second = lyrics.lookup("Other", "Artist", duration=100, root=root, now=501, provider=limited)
            self.assertEqual(first["state"], "error")
            self.assertEqual(first["retryAfter"], 120)
            self.assertEqual(second["state"], "error")
            self.assertGreaterEqual(second["retryAfter"], 118)
            self.assertEqual(calls, 1)

    def test_get_404_falls_back_to_documented_structured_search(self):
        urls = []

        def fetcher(url):
            urls.append(url)
            if "/api/get?" in url:
                raise urllib.error.HTTPError(url, 404, "missing", {}, None)
            return [self.record()]

        with mock.patch.object(lyrics.time, "sleep") as sleep:
            result = lyrics.provider_lookup("Title", "Artist", "Album", 100, fetcher)
        self.assertEqual(len(result), 1)
        self.assertIn("/api/get?", urls[0])
        self.assertIn("duration=100", urls[0])
        self.assertIn("/api/search?", urls[1])
        sleep.assert_called_once_with(0.25)



class LyricsCoverageTests(unittest.TestCase):
    """Regression tests for normalization, fallback coverage, transient errors and sync safety."""

    def record(self, **changes):
        value = {
            "id": 7,
            "trackName": "Song",
            "artistName": "Artist",
            "albumName": "Album",
            "duration": 180.0,
            "instrumental": False,
            "plainLyrics": "Plain line 1\nPlain line 2",
            "syncedLyrics": "[00:01.00] Line one\n[00:04.00] Line two",
        }
        value.update(changes)
        return value

    def test_artist_slash_separator_matches_compound_credit(self):
        record = self.record(trackName="luther (with sza)", artistName="Kendrick Lamar/SZA",
                             albumName="GNX", duration=178.0)
        selected = lyrics.select_record([record], "Luther (with sza)", "Kendrick Lamar & SZA", "GNX", 177.6)
        self.assertIsNotNone(selected)
        self.assertEqual(selected["id"], 7)
        self.assertTrue(lyrics.record_matches(record, "Luther (with sza)", "Kendrick Lamar & SZA", 177.6))

    def test_normalized_title_fallback_accepts_remaster_but_rejects_live_contradiction(self):
        remaster = self.record(trackName="Song", artistName="Artist", albumName="Album", duration=180.0)
        selected = lyrics.select_record([remaster], "Song (Remastered 2011)", "Artist", "Album", 180.5)
        self.assertIsNotNone(selected)
        self.assertEqual(selected["id"], 7)

        live = self.record(id=8, trackName="Song (Live)", artistName="Artist", duration=180.0)
        self.assertIsNone(lyrics.select_record([live], "Song", "Artist", "Album", 180.0))
        self.assertIsNone(lyrics.select_record([remaster], "Other Song", "Artist", "Album", 180.0))
        self.assertIsNone(lyrics.select_record([self.record(trackName="Song", duration=215.0)],
                                               "Song", "Artist", "Album", 180.0))
        self.assertIsNone(lyrics.select_record([self.record(trackName="Song", artistName="Other Artist")],
                                               "Song", "Artist", "Album", 180.0))

    def test_lookup_searches_normalized_variants_and_primary_artist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = []

            def provider(title, artist, album, duration):
                calls.append((title, artist))
                if title == "Song (feat. Guest) - Remastered 2011" and artist == "Main Artist & Guest":
                    return []
                if title == "Song" and artist == "Main Artist":
                    return [self.record(trackName="Song", artistName="Main Artist", albumName="Album", duration=180.0)]
                return []

            result = lyrics.lookup("Song (feat. Guest) - Remastered 2011", "Main Artist & Guest",
                                   "Album", 180.0, root=root, now=1000, provider=provider)
            self.assertEqual(result["state"], "synced")
            self.assertIn(("Song", "Main Artist"), calls)
            self.assertLessEqual(len(calls), 8)

    def test_transient_5xx_is_retried_bounded_and_never_cached_as_miss(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = 0

            def failing(*args):
                nonlocal calls
                calls += 1
                raise urllib.error.HTTPError("https://lrclib.net/api/get", 503, "unavailable", {}, None)

            with mock.patch.object(lyrics.time, "sleep"):
                first = lyrics.lookup("Song", "Artist", duration=100, root=root, now=1000, provider=failing)
            self.assertEqual(first["state"], "error")
            self.assertGreaterEqual(calls, 2)
            self.assertLessEqual(calls, 3)
            cache_files = [p for p in root.glob("*.json") if p.name != "rate-limit.json"]
            self.assertEqual(cache_files, [])

            def good(*args):
                return self.record(trackName="Song", artistName="Artist", duration=100.0)

            second = lyrics.lookup("Song", "Artist", duration=100, root=root, now=1001, provider=good)
            self.assertEqual(second["state"], "synced")

    def test_timeout_is_retried_and_not_cached(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = 0

            def timeout(*args):
                nonlocal calls
                calls += 1
                raise TimeoutError("provider timed out")

            with mock.patch.object(lyrics.time, "sleep"):
                result = lyrics.lookup("Song", "Artist", duration=100, root=root, now=1000, provider=timeout)
            self.assertEqual(result["state"], "error")
            self.assertGreaterEqual(calls, 2)
            self.assertLessEqual(calls, 3)
            self.assertEqual([p for p in root.glob("*.json") if p.name != "rate-limit.json"], [])

    def test_plain_provider_fallback_when_lrclib_misses(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plain_calls = []
            provider_calls = []

            def missing(title, artist, album, duration):
                provider_calls.append((title, artist))
                return []

            def plain(artist, title):
                plain_calls.append((artist, title))
                return "Plain line 1\nPlain line 2"

            result = lyrics.lookup("Only Plain", "Artist", "Album", 180.0, root=root, now=1000,
                                   provider=missing, plain_provider=plain)
            self.assertEqual(result["state"], "plain")
            self.assertEqual(result["source"], "lyrics.ovh")
            self.assertEqual(result["plainText"], "Plain line 1\nPlain line 2")
            self.assertFalse(result["cached"])
            self.assertGreaterEqual(len(plain_calls), 1)
            cached = lyrics.lookup("Only Plain", "Artist", "Album", 180.0, root=root, now=1001,
                                   provider=missing, plain_provider=plain)
            self.assertTrue(cached["cached"])
            self.assertEqual(len(plain_calls), 1)

    def test_genuine_miss_uses_short_negative_ttl_and_long_positive_ttl(self):
        self.assertLessEqual(lyrics.NEGATIVE_TTL, 60 * 60)
        self.assertGreaterEqual(lyrics.POSITIVE_TTL, 7 * 24 * 60 * 60)

    def test_active_line_index_rejects_negative_and_nonfinite_positions(self):
        lines = [{"timestampMs": 1000, "text": "one"}, {"timestampMs": 4000, "text": "two"}]
        self.assertEqual(lyrics.active_line_index(lines, -5), -1)
        self.assertEqual(lyrics.active_line_index(lines, float("nan")), -1)
        self.assertEqual(lyrics.active_line_index(lines, float("inf")), -1)
        self.assertEqual(lyrics.active_line_index(lines, 999), -1)
        self.assertEqual(lyrics.active_line_index(lines, 1000), 0)
        self.assertEqual(lyrics.active_line_index(lines, 5000), 1)

    def test_lrc_offset_shifts_timestamps_and_clamps_at_zero(self):
        parsed = lyrics.parse_lrc("[offset:+500]\n[00:00.200] Early\n[00:01.20] First")
        self.assertEqual(parsed, [
            {"timestampMs": 0, "text": "Early"},
            {"timestampMs": 700, "text": "First"},
        ])
        delayed = lyrics.parse_lrc("[offset:-500]\n[00:01.20] First")
        self.assertEqual(delayed, [{"timestampMs": 1700, "text": "First"}])

    def test_normalized_title_fallback_accepts_remastered_record_for_plain_title(self):
        remastered = self.record(trackName="Song (Remastered 2011)", artistName="Artist", duration=180.0)
        selected = lyrics.select_record([remastered], "Song", "Artist", "Album", 180.0)
        self.assertIsNotNone(selected)
        self.assertEqual(selected["id"], 7)

    def test_select_prefers_synced_relaxed_record_over_strict_plain_record(self):
        strict_plain = self.record(id=11, trackName="Song", artistName="Artist", syncedLyrics="")
        relaxed_synced = self.record(id=12, trackName="Song (Remastered 2011)", artistName="Artist", duration=180.0)
        selected = lyrics.select_record([strict_plain, relaxed_synced], "Song", "Artist", "Album", 180.0)
        self.assertIsNotNone(selected)
        self.assertEqual(selected["id"], 12)

    def test_rate_limit_still_allows_plain_provider_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lyrics.atomic_json(root / "rate-limit.json", {"schemaVersion": lyrics.SCHEMA_VERSION, "until": 1120})
            provider_calls = []

            def provider(*args):
                provider_calls.append(args)
                return []

            result = lyrics.lookup("Song", "Artist", duration=100, root=root, now=1000,
                                   provider=provider, plain_provider=lambda artist, title: "Plain body")
            self.assertEqual(result["state"], "plain")
            self.assertEqual(result["source"], "lyrics.ovh")
            self.assertEqual(provider_calls, [])

    def test_old_schema_cache_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = lyrics.track_identity("Song", "Artist", 100)
            lyrics.atomic_json(lyrics.cache_path(key, root), {
                "schemaVersion": 1, "trackKey": key, "expiresAt": 9999,
                "result": {"state": "unavailable", "trackKey": key, "lines": []},
            })
            self.assertIsNone(lyrics.read_cache(key, root, 1000))


    def test_plain_queries_keep_comma_artist_names_and_prioritize_normalized_title(self):
        self.assertEqual(lyrics.artist_variants("Tyler, The Creator"), ["Tyler, The Creator"])
        self.assertIn("Kendrick Lamar", lyrics.artist_variants("Kendrick Lamar & SZA"))
        self.assertEqual(
            lyrics.plain_queries("Song (feat. Guest) - Remastered 2011", "Main Artist & Guest"),
            [("Main Artist & Guest", "Song (feat. Guest) - Remastered 2011"), ("Main Artist", "Song")],
        )

    def test_plain_provider_definitive_misses_cache_unavailable_while_timeout_is_retryable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def missing(title, artist, album, duration):
                return []

            def not_found(artist, title):
                raise urllib.error.HTTPError("https://api.lyrics.ovh/v1/x/y", 404, "missing", {}, None)

            first = lyrics.lookup("Only Plain", "Artist", duration=100, root=root, now=1000,
                                  provider=missing, plain_provider=not_found)
            self.assertEqual(first["state"], "unavailable")
            self.assertFalse(first["cached"])
            second = lyrics.lookup("Only Plain", "Artist", duration=100, root=root, now=1001,
                                   provider=missing, plain_provider=not_found)
            self.assertTrue(second["cached"])
            self.assertEqual(second["state"], "unavailable")

            def invalid(artist, title):
                raise urllib.error.HTTPError("https://api.lyrics.ovh/v1/x/y", 400, "invalid", {}, None)

            invalid_result = lyrics.lookup("Invalid Plain", "Artist", duration=100, root=root, now=1500,
                                           provider=missing, plain_provider=invalid)
            self.assertEqual(invalid_result["state"], "unavailable")

            def timed_out(artist, title):
                raise TimeoutError("plain provider timed out")

            miss = lyrics.lookup("Timeout Plain", "Artist", duration=100, root=root, now=2000,
                                 provider=missing, plain_provider=timed_out)
            self.assertEqual(miss["state"], "error")
            self.assertTrue(miss.get("retryable"))
            timeout_key = lyrics.track_identity("Timeout Plain", "Artist", 100)
            self.assertFalse(lyrics.cache_path(timeout_key, root).exists())
