"""Alias for app.services_live."""

from app.services_live import *  # noqa: F401,F403
import app.services_live as _core  # noqa: E402

globals().update({name: getattr(_core, name) for name in dir(_core) if not name.startswith("__")})
