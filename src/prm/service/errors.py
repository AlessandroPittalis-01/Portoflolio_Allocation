"""Errors of the service layer: a code for machines, a message already in the user's language."""

from __future__ import annotations


class ServiceError(Exception):
    """Reported to the user as ``{"error": code, "field": field, "message": message}`` (HTTP 400 later)."""

    def __init__(self, code: str, message: str, field: str | None = None):
        super().__init__(message)
        self.code, self.message, self.field = code, message, field

    def to_dict(self) -> dict:
        return {"error": self.code, "field": self.field, "message": self.message}
