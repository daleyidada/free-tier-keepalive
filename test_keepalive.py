"""Unit tests for keepalive.py (no network access required)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import keepalive
from keepalive import ConfigError, Target, evaluate_response, load_config, parse_target


class ParseTargetTests(unittest.TestCase):
    def test_minimal_target_gets_defaults(self) -> None:
        target = parse_target({"url": "https://example.com/"}, 0)
        self.assertEqual(target.name, "https://example.com/")
        self.assertEqual(target.expect_status, 200)
        self.assertIsNone(target.keyword)
        self.assertIsNone(target.timeout)

    def test_full_target(self) -> None:
        target = parse_target(
            {
                "name": "site",
                "url": "http://example.com/health",
                "expect_status": 204,
                "keyword": "ok",
                "timeout": 5,
            },
            0,
        )
        self.assertEqual(target.name, "site")
        self.assertEqual(target.expect_status, 204)
        self.assertEqual(target.keyword, "ok")
        self.assertEqual(target.timeout, 5.0)

    def test_missing_url_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            parse_target({"name": "no-url"}, 0)

    def test_non_http_url_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            parse_target({"url": "ftp://example.com/"}, 0)

    def test_bad_expect_status_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            parse_target({"url": "https://example.com/", "expect_status": 99}, 0)
        with self.assertRaises(ConfigError):
            parse_target({"url": "https://example.com/", "expect_status": "200"}, 0)

    def test_bad_timeout_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            parse_target({"url": "https://example.com/", "timeout": 0}, 0)
        with self.assertRaises(ConfigError):
            parse_target({"url": "https://example.com/", "timeout": -3}, 0)

    def test_non_object_entry_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            parse_target("https://example.com/", 0)


class LoadConfigTests(unittest.TestCase):
    def write_config(self, content: str) -> Path:
        tmp = tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8"
        )
        tmp.write(content)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink, missing_ok=True)
        return Path(tmp.name)

    def test_loads_valid_config(self) -> None:
        path = self.write_config(
            json.dumps(
                {
                    "targets": [
                        {"name": "a", "url": "https://example.com/"},
                        {"url": "https://example.org/", "keyword": "Example"},
                    ]
                }
            )
        )
        targets = load_config(path)
        self.assertEqual(len(targets), 2)
        self.assertEqual(targets[0].name, "a")
        self.assertEqual(targets[1].keyword, "Example")

    def test_missing_file_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            load_config("/nonexistent/definitely-not-here.json")

    def test_invalid_json_rejected(self) -> None:
        path = self.write_config("{not json")
        with self.assertRaises(ConfigError):
            load_config(path)

    def test_empty_targets_rejected(self) -> None:
        path = self.write_config(json.dumps({"targets": []}))
        with self.assertRaises(ConfigError):
            load_config(path)

    def test_missing_targets_key_rejected(self) -> None:
        path = self.write_config(json.dumps({"sites": []}))
        with self.assertRaises(ConfigError):
            load_config(path)


class EvaluateResponseTests(unittest.TestCase):
    def test_healthy_response_has_no_problems(self) -> None:
        target = Target(name="t", url="https://example.com/", keyword="hello")
        self.assertEqual(evaluate_response(target, 200, "say hello world"), [])

    def test_wrong_status_flagged(self) -> None:
        target = Target(name="t", url="https://example.com/", expect_status=200)
        problems = evaluate_response(target, 503, "")
        self.assertEqual(len(problems), 1)
        self.assertIn("503", problems[0])

    def test_missing_keyword_flagged(self) -> None:
        target = Target(name="t", url="https://example.com/", keyword="hello")
        problems = evaluate_response(target, 200, "goodbye")
        self.assertEqual(len(problems), 1)
        self.assertIn("hello", problems[0])

    def test_no_response_flagged(self) -> None:
        target = Target(name="t", url="https://example.com/")
        self.assertEqual(evaluate_response(target, None, ""), ["no response"])

    def test_expected_error_status_can_pass(self) -> None:
        # Some endpoints are healthy precisely when they answer 401/404.
        target = Target(name="t", url="https://example.com/", expect_status=401)
        self.assertEqual(evaluate_response(target, 401, "unauthorized"), [])


class MainTests(unittest.TestCase):
    def test_main_returns_2_for_missing_config(self) -> None:
        self.assertEqual(
            keepalive.main(["--config", "/nonexistent/nope.json"]), 2
        )

    def test_main_returns_2_for_bad_timeout(self) -> None:
        self.assertEqual(keepalive.main(["--timeout", "0"]), 2)


if __name__ == "__main__":
    unittest.main()
