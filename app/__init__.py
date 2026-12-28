from app import _main_base as _base
from app import services_live as _services_live

_base.templates.env.globals["services_live"] = _services_live
