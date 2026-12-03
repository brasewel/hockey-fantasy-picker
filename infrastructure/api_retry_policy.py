"""Provider-aware HTTP retry policy."""

from urllib3.util.retry import Retry


class ProtectedRetry(Retry):
    """Never automatically retry HTTP 429 responses."""

    def is_retry(
        self,
        method,
        status_code,
        has_retry_after=False,
    ):
        if status_code == 429:
            return False

        return super().is_retry(
            method,
            status_code,
            has_retry_after,
        )


def build_yahoo_retry(protection_enabled):
    retry_class = (
        ProtectedRetry
        if protection_enabled
        else Retry
    )

    statuses = (
        (500, 502, 503, 504)
        if protection_enabled
        else (429, 500, 502, 503, 504)
    )

    return retry_class(
        total=4,
        connect=4,
        read=3,
        status=3,
        other=2,
        backoff_factor=2,
        backoff_max=30,
        status_forcelist=statuses,
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
        raise_on_status=False,
    )
