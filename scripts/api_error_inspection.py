"""Inspect structured HTTP errors without logging secrets."""


def find_rate_limit_response(error):
    pending = [error]
    visited = set()

    while pending:
        current = pending.pop()

        if current is None:
            continue

        identity = id(current)

        if identity in visited:
            continue

        visited.add(identity)

        response = getattr(
            current, "response", None
        )

        if (
            response is not None
            and getattr(
                response, "status_code", None
            ) == 429
        ):
            return response

        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)

        pending.extend([
            getattr(current, "__cause__", None),
            getattr(current, "__context__", None),
        ])

    return None
