#!/usr/bin/env python3
"""Open every public page in a browser and check what a visitor sees.

Run with:

    python scripts/visual_check.py

The script starts the app on a free local port with a temporary SQLite store
and the log mail provider. It walks every route in the app public page list at
320, 768 and 1280 pixels wide, saves a full-page screenshot for each view under
build/visual/<width>/<route>.png, and checks the open page for:

- horizontal scroll;
- an element wider than the viewport or outside its edge;
- text that overlaps other text;
- a clipped or cut-off heading;
- an image with no alt text;
- a tap target smaller than 44 by 44 pixels at 320 pixels wide;
- a missing headline, missing call to action, or missing price where expected.

It prints one PASS or FAIL line per page per width and one summary line. It
exits non-zero when any view fails.

The browser is Playwright's Chromium when installed, or a local Chrome or
Chromium when the runner already has one (GitHub Ubuntu runners do).
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

WIDTHS = (320, 768, 1280)
OUTPUT_DIR = ROOT / "build" / "visual"
CHECK_ENV = {
    "VACUA_SECRET_KEY": "visual-check-key-0123456789abcdef",
    "VACUA_EMAIL_SENDER": "check@example.com",
    "RESEND_API_KEY": "re_check",
    "VACUA_EMAIL_PROVIDER": "log",
    "VACUA_OWNER_TOKEN": "visual-owner-token-0123456789abcdef",
    "VACUA_INTAKE_URL": "",
    "VACUA_INTAKE_TOKEN": "",
    "VACUA_BASE_URL": "http://127.0.0.1",
    "VACUA_FORM_HOURLY_LIMIT": "1000",
    "VACUA_FORM_DAILY_LIMIT": "1000",
    "VACUA_MAIL_HOURLY_LIMIT": "1000",
    "VACUA_FORM_MIN_SECONDS": "2",
    "VACUA_TRUSTED_PROXY": "no",
}
SERVER_WRAPPER = (
    "import sys, urllib.request, uvicorn\n"
    "from app import main\n"
    "def _blocked(*args, **kwargs):\n"
    "    raise OSError('network is disabled in the visual check')\n"
    "urllib.request.urlopen = _blocked\n"
    "uvicorn.run(main.app, host='127.0.0.1', port=int(sys.argv[1]), log_level='warning')\n"
)
CHROME_CANDIDATES = (
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)

# Pages that include the shared pricing block and its primary action.
PRICE_PAGES = frozenset(
    {"/", "/services", "/sample-report", "/services/sample", "/sample-work", "/faq"}
)

LAYOUT_JS = r"""
(options) => {
  const vw = window.innerWidth;
  const tol = 1.5;
  const mobile = options.mobile;
  const findings = [];
  const doc = document.documentElement;
  const body = document.body;

  const styleHidden = (el) => {
    const style = getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") return true;
    if (parseFloat(style.opacity || "1") === 0) return true;
    return false;
  };
  const visible = (el) => {
    let node = el;
    while (node && node.nodeType === 1) {
      if (styleHidden(node)) return false;
      if (node.hasAttribute("hidden")) return false;
      node = node.parentElement;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  };
  const describe = (el) => {
    let name = el.tagName.toLowerCase();
    const cls = (el.getAttribute("class") || "").trim().split(/\s+/).filter(Boolean);
    if (cls.length) name += "." + cls.join(".");
    return name;
  };
  const words = (text) => String(text || "").replace(/\s+/g, " ").trim();

  // 1. Horizontal scroll.
  const pageWidth = Math.max(doc.scrollWidth, body ? body.scrollWidth : 0);
  if (pageWidth > vw + tol) {
    findings.push("horizontal scroll: page is " + pageWidth + "px wide at " + vw + "px");
  }

  // 2. Elements wider than the viewport or past its edges.
  const widerSeen = new Set();
  for (const el of document.querySelectorAll("body *")) {
    if (el.closest(".skip")) continue;
    if (!visible(el)) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width > vw + tol) {
      const key = "wide:" + describe(el);
      if (!widerSeen.has(key)) {
        widerSeen.add(key);
        findings.push(
          "element wider than viewport: <" + describe(el) + "> is " +
          Math.round(rect.width) + "px wide at " + vw + "px"
        );
      }
    } else if (rect.right > vw + tol || rect.left < -tol) {
      const key = "edge:" + describe(el);
      if (!widerSeen.has(key)) {
        widerSeen.add(key);
        findings.push(
          "element outside viewport: <" + describe(el) + "> runs from " +
          Math.round(rect.left) + " to " + Math.round(rect.right) +
          "px at " + vw + "px"
        );
      }
    }
  }

  // 3. Headings: visible, not clipped and not cut off at an edge.
  const headings = Array.from(document.querySelectorAll("h1, h2, h3, h4, h5, h6"));
  const h1s = headings.filter((el) => el.tagName === "H1");
  const visibleH1 = h1s.find((el) => visible(el) && words(el.innerText).length > 0);
  if (!visibleH1) {
    findings.push("missing headline: no visible main heading with text");
  }
  const headingSeen = new Set();
  for (const heading of headings) {
    if (!visible(heading)) continue;
    const tag = heading.tagName.toLowerCase();
    const label = tag + " '" + words(heading.innerText).slice(0, 40) + "'";
    const rect = heading.getBoundingClientRect();
    const ownStyle = getComputedStyle(heading);
    const ownClips =
      /(hidden|clip)/.test(ownStyle.overflowX) || /(hidden|clip)/.test(ownStyle.overflowY);
    if (
      ownClips &&
      (heading.scrollWidth > heading.clientWidth + tol ||
        heading.scrollHeight > heading.clientHeight + tol)
    ) {
      const key = "clip:" + label;
      if (!headingSeen.has(key)) {
        headingSeen.add(key);
        findings.push("clipped heading: " + label);
      }
    }
    if (rect.right > vw + tol || rect.left < -tol || rect.width > vw + tol) {
      const key = "edge:" + label;
      if (!headingSeen.has(key)) {
        headingSeen.add(key);
        findings.push(
          "cut-off heading: " + label + " runs from " + Math.round(rect.left) +
          " to " + Math.round(rect.right) + "px at " + vw + "px"
        );
      }
    }
    let parent = heading.parentElement;
    while (parent && parent !== body && parent !== doc) {
      const style = getComputedStyle(parent);
      const clips =
        /(hidden|clip)/.test(style.overflowX) || /(hidden|clip)/.test(style.overflowY);
      if (clips) {
        const box = parent.getBoundingClientRect();
        if (
          rect.left < box.left - tol || rect.right > box.right + tol ||
          rect.top < box.top - tol || rect.bottom > box.bottom + tol
        ) {
          const key = "clipbox:" + label;
          if (!headingSeen.has(key)) {
            headingSeen.add(key);
            findings.push("clipped heading: " + label + " is cut off by <" + describe(parent) + ">");
          }
        }
      }
      parent = parent.parentElement;
    }
  }

  // 4. Images need alt text.
  for (const img of document.images) {
    const alt = img.getAttribute("alt");
    if (alt === null || !alt.trim()) {
      findings.push(
        "image without alt text: " + (img.getAttribute("src") || "(no src)")
      );
    }
  }

  // 5. Text must not overlap other text.
  const textItems = [];
  const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    if (!words(node.nodeValue)) continue;
    const owner = node.parentElement;
    if (!owner) continue;
    if (["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE"].includes(owner.tagName)) continue;
    if (owner.closest(".skip")) continue;
    if (!visible(owner)) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const rect of Array.from(range.getClientRects())) {
      if (rect.width <= 1 || rect.height <= 1) continue;
      if (rect.right <= 0 || rect.left >= vw + 10000) continue;
      textItems.push({
        el: owner,
        left: rect.left,
        right: rect.right,
        top: rect.top,
        bottom: rect.bottom,
        text: words(node.nodeValue).slice(0, 30),
      });
    }
  }
  const overlapSeen = new Set();
  for (let i = 0; i < textItems.length; i += 1) {
    const a = textItems[i];
    for (let j = i + 1; j < textItems.length; j += 1) {
      const b = textItems[j];
      if (a.el === b.el || a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (w > 2 && h > 2) {
        const pair = [describe(a.el) + ": '" + a.text + "'", describe(b.el) + ": '" + b.text + "'"].sort();
        const key = pair.join(" | ");
        if (!overlapSeen.has(key)) {
          overlapSeen.add(key);
          findings.push("text overlaps another element: " + key);
        }
      }
    }
  }
  const elementBoxes = [];
  for (const el of document.querySelectorAll("body *")) {
    if (el.closest(".skip")) continue;
    if (["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "BR", "META", "LINK"].includes(el.tagName)) continue;
    if (!visible(el)) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 1 || rect.height <= 1) continue;
    elementBoxes.push({
      el,
      left: rect.left,
      right: rect.right,
      top: rect.top,
      bottom: rect.bottom,
    });
  }
  for (const item of textItems) {
    for (const box of elementBoxes) {
      if (box.el === item.el || box.el.contains(item.el) || item.el.contains(box.el)) continue;
      const w = Math.min(item.right, box.right) - Math.max(item.left, box.left);
      const h = Math.min(item.bottom, box.bottom) - Math.max(item.top, box.top);
      if (w > 2 && h > 2) {
        const key = describe(item.el) + ": '" + item.text + "' | <" + describe(box.el) + ">";
        if (!overlapSeen.has(key)) {
          overlapSeen.add(key);
          findings.push("text overlaps another element: " + key);
        }
      }
    }
  }

  // 6. Tap targets on the 320 pixel pass.
  if (mobile) {
    const tapSeen = new Set();
    const controls = document.querySelectorAll(
      'a[href], button, input:not([type="hidden"]), select, textarea, [role="button"]'
    );
    for (const el of controls) {
      if (el.closest(".skip")) continue;
      if (!visible(el)) continue;
      const rect = el.getBoundingClientRect();
      if (rect.right <= 0 || rect.bottom <= 0) continue;
      if (rect.width < 43.5 || rect.height < 43.5) {
        const label = describe(el) + " '" + words(el.innerText || el.value || el.getAttribute("aria-label") || "").slice(0, 30) + "'";
        if (!tapSeen.has(label)) {
          tapSeen.add(label);
          findings.push(
            "tap target under 44px: <" + label + "> is " +
            Math.round(rect.width) + "x" + Math.round(rect.height) + "px"
          );
        }
      }
    }
  }

  // 7. Headline, price and call to action where expected.
  const visibleText = body ? words(body.innerText) : "";
  if (options.checkPrice) {
    const price = words(options.expectedPrice);
    const priceNode = Array.from(document.querySelectorAll(".price")).find(
      (el) => visible(el) && words(el.innerText) === price
    );
    if (price && (!visibleText.includes(price) || !priceNode)) {
      findings.push("missing price: expected '" + price + "'");
    }
  }
  if (options.checkCta) {
    const cta = words(options.expectedCta);
    const href = options.expectedHref;
    const ctaNode = Array.from(document.querySelectorAll("a[href]")).find(
      (el) =>
        visible(el) &&
        words(el.innerText) === cta &&
        el.getAttribute("href") === href
    );
    if (!ctaNode) {
      findings.push(
        "missing call to action: expected '" + cta + "' linking to '" + href + "'"
      );
    }
  }

  return Array.from(new Set(findings));
}
"""


class VisualFailure(Exception):
    """One plain failure line for the visual check."""


def _plain(text: str, limit: int = 240) -> str:
    clean = " ".join(str(text).split())
    if len(clean) > limit:
        clean = clean[: limit - 3] + "..."
    return clean


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _expected_content():
    from app import fix_pages
    from app.content import CONTENT

    pricing = CONTENT["pricing"]
    cta_paths = set(PRICE_PAGES)
    cta_paths.update("/fix/" + record["slug"] for record in fix_pages.PAGES)
    return {
        "price": pricing["price"],
        "cta": pricing["cta"],
        "cta_href": pricing["cta_href"],
        "price_pages": set(PRICE_PAGES),
        "cta_pages": cta_paths,
    }


def _public_routes(root: Path, env: dict[str, str]) -> list[str]:
    answer = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app import main; print('\\n'.join(main.PUBLIC_PAGES))",
        ],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=60,
    )
    routes = [line.strip() for line in answer.stdout.splitlines() if line.strip()]
    if answer.returncode != 0 or not routes:
        raise VisualFailure("could not read the public route list from app.main")
    return routes


def _server_env(base: str, tmp: Path) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("VACUA_")
        and key not in ("DATABASE_URL", "TEST_DATABASE_URL", "REQUIRE_DATABASE")
    }
    env.update(CHECK_ENV)
    env["DATABASE_URL"] = "sqlite:///" + str(tmp / "visual.db")
    env["VACUA_EMAIL_LOG"] = str(tmp / "mail.log")
    env["VACUA_BASE_URL"] = base
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _start_server(root: Path, base: str, env: dict[str, str], tmp: Path):
    log_path = tmp / "server.log"
    port = base.rsplit(":", 1)[1]
    with log_path.open("w", encoding="utf-8") as handle:
        proc = subprocess.Popen(
            [sys.executable, "-c", SERVER_WRAPPER, port],
            cwd=str(root),
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            text=True,
        )
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise VisualFailure("the app stopped before the health path answered")
        try:
            with urllib.request.urlopen(base + "/healthz", timeout=1) as answer:
                if answer.status == 200 and answer.read().decode("utf-8", "replace").strip() == "ok":
                    return proc
        except Exception:
            time.sleep(0.15)
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    raise VisualFailure("the app did not answer the health path in time")


def _stop_server(proc) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def _route_file(route: str) -> Path:
    clean = route.strip("/")
    if not clean:
        return Path("index.png")
    return Path(*clean.split("/")).with_suffix(".png")


def _screenshot_path(route: str, width: int, output_dir: Path) -> Path:
    return output_dir / str(width) / _route_file(route)


def _launch_browser(playwright):
    errors = []
    attempts = [({}, "bundled chromium")]
    candidates = []
    if os.environ.get("CHROME_BIN"):
        candidates.append(os.environ["CHROME_BIN"])
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    candidates.extend(CHROME_CANDIDATES)
    seen = set()
    for candidate in candidates:
        if candidate in seen or not Path(candidate).is_file():
            continue
        seen.add(candidate)
        attempts.append(({"executable_path": candidate}, candidate))
    for options, label in attempts:
        try:
            return playwright.chromium.launch(args=["--no-sandbox"], **options)
        except Exception as error:  # noqa: BLE001 - try the next browser
            errors.append("%s: %s" % (label, _plain(error, 120)))
    raise VisualFailure(
        "could not start a browser (need Playwright Chromium or local Chrome): "
        + "; ".join(errors[:2])
    )


def _check_route(
    browser_page,
    route: str,
    width: int,
    base: str,
    content: dict,
    output_dir: Path,
) -> tuple[list[str], Path | None]:
    import playwright  # noqa: F401 - keep the dependency error plain below

    findings: list[str] = []
    screenshot = _screenshot_path(route, width, output_dir)
    try:
        browser_page.goto(base + route, wait_until="load", timeout=20000)
        options = {
            "mobile": width == 320,
            "checkPrice": route in content["price_pages"],
            "checkCta": route in content["cta_pages"],
            "expectedPrice": content["price"],
            "expectedCta": content["cta"],
            "expectedHref": content["cta_href"],
        }
        findings.extend(browser_page.evaluate(LAYOUT_JS, options))
        screenshot.parent.mkdir(parents=True, exist_ok=True)
        browser_page.screenshot(path=str(screenshot), full_page=True)
        if not screenshot.is_file() or screenshot.stat().st_size == 0:
            findings.append("screenshot was not saved: %s" % screenshot)
    except Exception as error:  # noqa: BLE001 - one plain finding line
        findings.append("could not check the page: %s" % _plain(error, 160))
    return sorted(dict.fromkeys(findings)), screenshot


def _run_visual(root: Path, output_dir: Path, out) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        out("FAIL visual check: the playwright package is not installed")
        return 1

    content = _expected_content()
    with tempfile.TemporaryDirectory(prefix="vacua-visual-check-") as temp_name:
        tmp = Path(temp_name)
        port = _free_port()
        base = "http://127.0.0.1:%d" % port
        env = _server_env(base, tmp)
        try:
            routes = _public_routes(root, env)
        except Exception as error:
            out("FAIL visual check: %s" % _plain(error))
            return 1
        proc = None
        try:
            proc = _start_server(root, base, env, tmp)
            views = 0
            failed_views = 0
            first_failure = ""
            with sync_playwright() as playwright:
                browser = _launch_browser(playwright)
                context = browser.new_context(viewport={"width": 1280, "height": 800})
                browser_page = context.new_page()
                try:
                    for route in routes:
                        for width in WIDTHS:
                            browser_page.set_viewport_size({"width": width, "height": 800})
                            findings, screenshot = _check_route(
                                browser_page, route, width, base, content, output_dir
                            )
                            views += 1
                            if findings:
                                failed_views += 1
                                detail = "; ".join(findings)
                                if not first_failure:
                                    first_failure = "%s at %spx: %s" % (route, width, detail)
                                out("FAIL %s at %spx: %s" % (route, width, detail))
                            else:
                                out(
                                    "PASS %s at %spx: %s"
                                    % (
                                        route,
                                        width,
                                        screenshot.relative_to(root).as_posix(),
                                    )
                                )
                finally:
                    context.close()
                    browser.close()
            if failed_views:
                out(
                    "FAIL visual check: %d of %d page views failed (%d pages at %d widths)."
                    % (failed_views, views, len(routes), len(WIDTHS))
                )
                return 1
            out(
                "PASS visual check: %d pages at %d widths (%d views), screenshots in %s."
                % (
                    len(routes),
                    len(WIDTHS),
                    views,
                    output_dir.relative_to(root).as_posix(),
                )
            )
            return 0
        except VisualFailure as error:
            out("FAIL visual check: %s" % _plain(error))
            return 1
        finally:
            _stop_server(proc)


def run(out=print, root: Path | None = None, output_dir: Path | None = None) -> int:
    base_root = ROOT if root is None else Path(root)
    base_output = (
        base_root / "build" / "visual" if output_dir is None else Path(output_dir)
    )
    try:
        return _run_visual(base_root, base_output, out)
    except Exception as error:  # noqa: BLE001 - one plain line
        out("FAIL visual check: unexpected error: %s" % _plain(error))
        return 1


def main(argv: list[str] | None = None, out=print) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments:
        out("Error: visual_check takes no arguments. Run: python scripts/visual_check.py")
        return 1
    return run(out=out)


if __name__ == "__main__":
    raise SystemExit(main())
