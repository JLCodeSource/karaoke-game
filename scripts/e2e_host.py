"""Make the e2e stack's host for the browser tests (stub)."""


def totp(secret: str, at: float) -> str:
    """The six-digit authenticator code for SECRET (base32) at unix time AT."""
    del secret, at
    return ""


def grant_command(compose: list[str], name: str) -> list[str]:
    """The command that makes NAME a host in the stack COMPOSE names."""
    del compose, name
    return []
