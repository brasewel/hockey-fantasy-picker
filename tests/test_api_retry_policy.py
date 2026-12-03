"""Offline retry and rate-limit regression tests."""

import unittest

from types import SimpleNamespace

from infrastructure.api_retry_policy import (
    ProtectedRetry,
    build_yahoo_retry,
)

from scripts.api_error_inspection import (
    find_rate_limit_response,
)


class APIRetryPolicyTests(unittest.TestCase):

    def test_protected_retry_blocks_429(self):
        retry = build_yahoo_retry(True)

        self.assertFalse(
            retry.is_retry("GET", 429, False)
        )

    def test_retry_after_does_not_bypass_protection(self):
        retry = build_yahoo_retry(True)

        self.assertFalse(
            retry.is_retry("GET", 429, True)
        )

    def test_transient_server_errors_retried(self):
        retry = build_yahoo_retry(True)

        for status in (500, 502, 503, 504):
            with self.subTest(status=status):
                self.assertTrue(
                    retry.is_retry("GET", status)
                )

    def test_unauthorized_not_retried(self):
        retry = build_yahoo_retry(True)

        self.assertFalse(
            retry.is_retry("GET", 401)
        )

    def test_forbidden_not_retried(self):
        retry = build_yahoo_retry(True)

        self.assertFalse(
            retry.is_retry("GET", 403)
        )

    def test_post_not_retried(self):
        retry = build_yahoo_retry(True)

        self.assertFalse(
            retry.is_retry("POST", 503)
        )

    def test_disabled_protection_preserves_retry(self):
        retry = build_yahoo_retry(False)

        self.assertTrue(
            retry.is_retry("GET", 429)
        )

    def test_retry_clone_preserves_policy(self):
        retry = build_yahoo_retry(True).new()

        self.assertIsInstance(
            retry, ProtectedRetry
        )

        self.assertFalse(
            retry.is_retry("GET", 429, True)
        )

    def test_existing_retry_limits_preserved(self):
        retry = build_yahoo_retry(True)

        self.assertEqual(retry.total, 4)
        self.assertEqual(retry.connect, 4)
        self.assertEqual(retry.read, 3)
        self.assertEqual(retry.status, 3)

    def test_direct_http_429_detected(self):
        error = RuntimeError("Provider error")

        response = SimpleNamespace(
            status_code=429,
            headers={"Retry-After": "900"},
        )

        error.response = response

        self.assertIs(
            find_rate_limit_response(error),
            response,
        )

    def test_nested_http_429_detected(self):
        inner = RuntimeError("Provider error")

        inner.response = SimpleNamespace(
            status_code=429
        )

        outer = ExceptionGroup(
            "Transport failure",
            [inner],
        )

        self.assertIs(
            find_rate_limit_response(outer),
            inner.response,
        )

    def test_generic_error_not_rate_limit(self):
        self.assertIsNone(
            find_rate_limit_response(
                RuntimeError("429 mentioned in text")
            )
        )

    def test_non_429_response_ignored(self):
        error = RuntimeError("Provider error")

        error.response = SimpleNamespace(
            status_code=503
        )

        self.assertIsNone(
            find_rate_limit_response(error)
        )

    def test_cyclic_exception_chain_safe(self):
        error = RuntimeError("Test")
        error.__cause__ = error

        self.assertIsNone(
            find_rate_limit_response(error)
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
