class DecisionError(Exception):
    """Base class for failures at the System One boundary."""


class APIError(DecisionError):
    """The service returned a non-success HTTP status."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(f"System One returned HTTP {status_code}")


class TransportError(DecisionError):
    """The HTTP request could not complete."""


class AuthenticationError(DecisionError):
    """A credential could not provide a valid bearer token."""


class InvalidResponseError(DecisionError):
    """The service response does not match the requested decision contract."""
