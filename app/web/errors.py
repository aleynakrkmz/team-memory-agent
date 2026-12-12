"""Errors the Live Mode API returns as JSON."""


class ApiError(Exception):
    """A request the server can refuse with a clear message."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
