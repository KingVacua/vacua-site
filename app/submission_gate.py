"""Alias for ``app.gate``."""
from app.gate import *  # noqa: F401,F403
import app.gate as _gate

# expose module-level aliases
gate = _gate.gate
submission_gate = _gate.submission_gate
__all__ = getattr(_gate, "__all__", [])
