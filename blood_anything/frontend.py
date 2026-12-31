"""Shared failure boundary for optional trusted source frontends."""


class FrontendUnavailable(RuntimeError):
    """The trusted frontend could not establish source admission."""
