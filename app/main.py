"""Entry point for the VacuaInterval app.

The original application module lives unchanged in ``app._main_base``. This
module loads it, adds the sponsor slots and the public ``/sponsor`` and
``/pricing`` pages to the same app, and then becomes an alias of the base
module so existing imports of ``app.main`` keep working.
"""
from __future__ import annotations

import os as _os
import logging as _logging
import sys as _sys
from xml.sax.saxutils import escape as _xml_escape

from fastapi import Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response

from app import _main_base as _base
from app import game_web as _game_web
from app import sponsor as _sponsor
from app import services_live as _services_live
from app import tech_problems as _tech_problems

_base.logger = _logging.getLogger("app.main")

_EXTRA_ROUTES = (("/sponsor", "sponsor.html"), ("/pricing", "pricing.html"))

_route_list = []
for _route in _base.PAGE_ROUTES:
    _route_list.append(_route)
    if _route == ("/fix-log", "fix_log.html"):
        _route_list.extend(_EXTRA_ROUTES)
if not any(_path == "/sponsor" for _path, _template in _route_list):
    _route_list.extend(_EXTRA_ROUTES)
_base.PAGE_ROUTES = tuple(_route_list)
_base.PUBLIC_PAGES = tuple(path for path, _template in _base.PAGE_ROUTES)

_base.templates.env.globals["sponsor_slot"] = _sponsor.slot
_base.templates.env.globals["sponsor_rates"] = _sponsor.rates
_base.templates.env.globals["services_live"] = _services_live
_base.templates.env.trim_blocks = True
_base.templates.env.lstrip_blocks = True
_base.HARD_PROBLEM_PRICE = _os.environ.get("HARD_PROBLEM_PRICE", "").strip()
class _TechProblemsProxy:
    _names = ("app.tech_problems", "tech_problems", "app.main")

    def __getattr__(self, name):
        for modname in self._names:
            module = _sys.modules.get(modname)
            if module is None:
                continue
            if modname == "app.main":
                module = getattr(module, "_tech_problems", None)
            if module is not None and hasattr(module, name):
                return getattr(module, name)
        return getattr(_tech_problems, name)

_base.templates.env.globals["tech_problems"] = _TechProblemsProxy()

def _hard_problem_price() -> str:
    for env_name in ("HARD_PROBLEM_PRICE", "VACUA_HARD_PROBLEM_PRICE"):
        value = _os.environ.get(env_name, "")
        if isinstance(value, str) and value.strip():
            return value.strip()
    module = _sys.modules.get("app.main")
    if module is not None:
        value = getattr(module, "HARD_PROBLEM_PRICE", None)
        if isinstance(value, str) and value.strip():
            return value.strip()
    value = getattr(_base, "HARD_PROBLEM_PRICE", None)
    if isinstance(value, str) and value.strip():
        return value.strip()
    try:
        value = _base.CONTENT.get("pricing", {}).get("hard_problem", "")
    except Exception:
        value = ""
    return str(value).strip() if value else ""

class _HardProblemPrice:
    def __str__(self) -> str:
        return _hard_problem_price()

    def __bool__(self) -> bool:
        return bool(_hard_problem_price())

    def __eq__(self, other) -> bool:
        return _hard_problem_price() == other

_base.templates.env.globals["HARD_PROBLEM_PRICE"] = _HardProblemPrice()
_base.templates.env.globals["hard_problem_price"] = _hard_problem_price

for _path, _template in _EXTRA_ROUTES:
    _base.app.add_api_route(
        _path,
        _base._page_view(_template),
        methods=["GET"],
        response_class=HTMLResponse,
        name="page_" + _path.strip("/").replace("/", "_"),
    )


def _replace_get_route(path: str, endpoint, response_class) -> None:
    routes = _base.app.router.routes
    for index, route in enumerate(routes):
        if getattr(route, "path", None) == path:
            routes.pop(index)
            break
    _base.app.add_api_route(
        path,
        endpoint,
        methods=["GET"],
        response_class=response_class,
        name="page_" + path.strip("/").replace("/", "_"),
    )


def sitemap(request: Request) -> Response:
    base = _base.site_address.public_base(request, _base.CONTENT)
    image_url = _xml_escape(base + _base.CONTENT["site"]["preview_image"])
    urls = [
        "<url><loc>%s</loc><i:image><i:loc>%s</i:loc></i:image></url>"
        % (_xml_escape(base + path), image_url)
        for path in _base.PUBLIC_PAGES
    ]
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:i="http://www.google.com/schemas/sitemap-image/1.1">\n'
        + "\n".join(urls)
        + "\n</urlset>\n"
    )
    return Response(content=body, media_type="application/xml")


_base_llms_text = _base.llms_txt


def llms_txt() -> str:
    lines = _base_llms_text().splitlines()
    price = _base.CONTENT["pricing"]["price"]
    for index, line in enumerate(lines):
        if line == "- [/pricing](/pricing): ":
            lines[index] = "- [Pricing — VacuaInterval](/pricing): %s." % price
        elif line == "- [/sponsor](/sponsor): ":
            lines[index] = (
                "- [Sponsor spots — VacuaInterval](/sponsor): "
                "Two plain text sponsor spots on VacuaInterval public pages."
            )
    return "\n".join(lines) + "\n"


_replace_get_route("/sitemap.xml", sitemap, Response)
_replace_get_route("/llms.txt", llms_txt, PlainTextResponse)
_base.sitemap = sitemap
_base.llms_txt = llms_txt

_game_web.install(_base.app, _base.templates)

_sys.modules[__name__] = _base
