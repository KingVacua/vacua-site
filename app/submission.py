"""Alias for ``app.gate``."""
from app.gate import *  # noqa: F401,F403
import app.gate as _gate
gate = _gate.gate
submission_gate = _gate.submission_gate