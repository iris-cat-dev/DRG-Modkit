"""Shared checks for the isolated SDK regression scenarios."""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)
