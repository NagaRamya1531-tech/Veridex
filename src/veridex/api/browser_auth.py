"""Opt-in browser sign-in for the existing hosted Supabase project.

Only a managed Supabase HTTPS origin and an explicitly publishable key can
cross the browser boundary. No app-side password exchange or refresh token.
"""

import re

from pydantic import BaseModel

from .security import CSP
from .settings import Settings


class BrowserAuth(BaseModel):
    origin: str
    publishable_key: str


def configuration(settings: Settings) -> BrowserAuth | None:
    if (
        settings.profile != "production"
        or settings.auth_mode != "supabase"
        or not settings.supabase_url
        or settings.publishable_key is None
    ):
        return None
    origin = settings.supabase_url.removesuffix("/")
    key = settings.publishable_key.get_secret_value()
    # Never hand off a service-role JWT, sb_secret key, custom domain, or
    # unrestricted origin to the browser. This is purposely narrow.
    if not re.fullmatch(
        r"https://[a-z0-9]{10,40}\.supabase\.co", origin
    ) or not re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]{16,128}", key):
        return None
    return BrowserAuth(origin=origin, publishable_key=key)


def login_csp(settings: Settings, path: str) -> str:
    cfg = configuration(settings) if path == "/" else None
    if cfg is None:
        return CSP
    return CSP.replace("connect-src 'self';", f"connect-src 'self' {cfg.origin};", 1)
