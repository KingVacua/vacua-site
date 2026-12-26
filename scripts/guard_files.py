"""Read-only safety checks for public templates and static files.

The public guards must fail plainly when a text template or asset is missing,
empty, unreadable, too large, a symlink outside its public folder, or the wrong
type. This module does no writes and no network calls.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path
from urllib.parse import unquote

MAX_PUBLIC_FILE_BYTES = 1_000_000

TEMPLATE_SUFFIXES = frozenset({".html"})
EXPECTED_TEMPLATE_FILES = (
    "404.html",
    "base.html",
    "contact.html",
    "faq.html",
    "fix_index.html",
    "fix_page.html",
    "game.html",
    "game_loader.html",
    "index.html",
    "leave_result.html",
    "limits.html",
    "novel.html",
    "owner.html",
    "privacy.html",
    "sample_report.html",
    "sample_work.html",
    "partials/blocks.html",
    "partials/footer.html",
    "partials/header.html",
    "partials/pricing.html",
    "services.html",
    "services_sample.html",
    "signup_link.html",
    "universe.html",
)
EXPECTED_STATIC_FILES = ("preview.png", "style.css")
STATIC_SUFFIXES = frozenset(
    {
        ".css",
        ".js",
        ".mjs",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".webp",
        ".ico",
        ".woff",
        ".woff2",
        ".ttf",
    }
)
TEXT_SUFFIXES = frozenset(
    {".css", ".js", ".mjs", ".svg", ".txt", ".xml", ".json", ".webmanifest", ".html"}
)
IMAGE_SIGNATURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".ico": (b"\x00\x00\x01\x00",),
    ".woff": (b"wOFF",),
    ".woff2": (b"wOF2",),
    ".ttf": (b"\x00\x01\x00\x00", b"true"),
}


def display_path(path: Path, root: Path | None) -> str:
    path = Path(path)
    if root is not None:
        try:
            return path.relative_to(Path(root)).as_posix()
        except ValueError:
            pass
    return str(path)


def _is_within(path: Path, base: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
        return True
    except (OSError, ValueError):
        return False


def _read_bytes(path: Path) -> tuple[bytes | None, str | None]:
    try:
        with path.open("rb") as handle:
            return handle.read(), None
    except OSError:
        return None, "is not readable"


def _content_problem(path: Path, suffix: str) -> str | None:
    """Return one plain reason for a regular file, or None when it is safe."""
    try:
        info = path.stat()
    except OSError:
        return "is not readable"
    if not stat.S_ISREG(info.st_mode):
        return "is not a regular file"
    if info.st_size == 0:
        return "is empty"
    if info.st_size > MAX_PUBLIC_FILE_BYTES:
        return "is too large (%d bytes, limit %d)" % (
            info.st_size,
            MAX_PUBLIC_FILE_BYTES,
        )
    data, problem = _read_bytes(path)
    if problem:
        return problem
    assert data is not None
    if suffix in TEXT_SUFFIXES:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return "is not valid UTF-8 text"
        if "\x00" in text:
            return "contains a NUL character"
        return None
    if suffix == ".webp":
        if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
            return "content does not match its file type"
        return None
    signatures = IMAGE_SIGNATURES.get(suffix)
    if signatures and not any(data.startswith(sign) for sign in signatures):
        return "content does not match its file type"
    return None


def _validate_tree(
    base: Path,
    root: Path,
    allowed_suffixes: frozenset[str],
    problems: list[str],
    seen_dirs: set[Path] | None = None,
) -> None:
    root = Path(root)
    app_root = root / "app"
    display_base = display_path(base, root)
    if seen_dirs is None:
        seen_dirs = set()
    if (base.is_symlink() or not _is_within(base, root)) and not _is_within(
        base, app_root
    ):
        problems.append("%s: symlink points outside app" % display_base)
        return
    if not _is_within(base, root):
        problems.append("%s: symlink points outside the project" % display_base)
        return
    try:
        info = base.stat()
    except FileNotFoundError:
        problems.append("%s: missing directory" % display_base)
        return
    except OSError:
        problems.append("%s: is not readable" % display_base)
        return
    if not stat.S_ISDIR(info.st_mode):
        problems.append("%s: is not a directory" % display_base)
        return
    try:
        resolved_dir = base.resolve()
    except OSError:
        problems.append("%s: is not readable" % display_base)
        return
    if resolved_dir in seen_dirs:
        return
    seen_dirs.add(resolved_dir)
    if not os.access(base, os.R_OK | os.X_OK):
        problems.append("%s: is not readable" % display_base)
        return
    try:
        entries = sorted(base.iterdir(), key=lambda item: item.name)
    except OSError:
        problems.append("%s: is not readable" % display_base)
        return

    for path in entries:
        display = display_path(path, root)
        try:
            link_info = path.lstat()
        except OSError:
            problems.append("%s: is not readable" % display)
            continue
        if stat.S_ISLNK(link_info.st_mode):
            try:
                resolved = path.resolve(strict=True)
            except (OSError, RuntimeError):
                problems.append("%s: symlink is broken or loops" % display)
                continue
            if not _is_within(resolved, base):
                problems.append(
                    "%s: symlink points outside %s" % (display, display_base)
                )
                continue
            if resolved.is_dir():
                if resolved not in seen_dirs:
                    _validate_tree(
                        path,
                        root,
                        allowed_suffixes,
                        problems,
                        seen_dirs,
                    )
                continue
            suffix = path.suffix.lower()
            if suffix not in allowed_suffixes:
                problems.append(
                    "%s: has a wrong file type %s"
                    % (display, suffix or "(none)")
                )
                continue
            reason = _content_problem(resolved, suffix)
            if reason:
                problems.append("%s: %s" % (display, reason))
            continue
        if stat.S_ISDIR(link_info.st_mode):
            _validate_tree(path, root, allowed_suffixes, problems, seen_dirs)
            continue
        suffix = path.suffix.lower()
        if suffix not in allowed_suffixes:
            problems.append(
                "%s: has a wrong file type %s" % (display, suffix or "(none)")
            )
            continue
        reason = _content_problem(path, suffix)
        if reason:
            problems.append("%s: %s" % (display, reason))


def public_file_problems(
    root: Path,
    static_suffixes: frozenset[str] | None = None,
    template_suffixes: frozenset[str] | None = None,
) -> list[str]:
    """Return one plain line for each unsafe public template or static file."""
    root = Path(root)
    problems: list[str] = []
    templates = root / "app" / "templates"
    static = root / "app" / "static"
    _validate_tree(
        templates,
        root,
        template_suffixes or TEMPLATE_SUFFIXES,
        problems,
    )
    _validate_tree(
        static,
        root,
        static_suffixes or STATIC_SUFFIXES,
        problems,
    )
    if (root / "app" / "main.py").is_file():
        for name in EXPECTED_TEMPLATE_FILES:
            expected = templates / name
            if not expected.exists() and not expected.is_symlink():
                problems.append("app/templates/%s: file is missing" % name)
        for name in EXPECTED_STATIC_FILES:
            expected = static / name
            if not expected.exists() and not expected.is_symlink():
                problems.append("app/static/%s: file is missing" % name)
    return sorted(problems)


def static_file_problem(
    url_path: str,
    root: Path,
    static_suffixes: frozenset[str] | None = None,
) -> str | None:
    """Return one plain reason for an unsafe /static/ URL, or None."""
    decoded = unquote(url_path)
    if any(ord(char) < 32 or char == "\x7f" for char in decoded):
        return "static file %s has an invalid character in its path" % url_path
    if "\\" in decoded:
        return "static file %s has an invalid character in its path" % url_path
    prefix = "/static/"
    if not decoded.startswith(prefix):
        return None
    relative = decoded[len(prefix) :]
    parts = relative.split("/")
    if not relative or any(part in ("", ".", "..") for part in parts):
        return "static file %s has an unsafe path" % url_path
    base = Path(root) / "app" / "static"
    if not base.is_dir():
        return "static directory app/static is missing"
    target = base.joinpath(*parts)
    if target.is_symlink():
        try:
            target.resolve(strict=True)
        except (OSError, RuntimeError):
            return "static file %s is a broken symlink" % url_path
    try:
        resolved = target.resolve(strict=True)
    except FileNotFoundError:
        # Let the HTTP request report the normal 404 line.
        return None
    except OSError:
        return "static file %s is not readable" % url_path
    if not _is_within(resolved, base):
        return "static file %s is a symlink outside app/static" % url_path
    if resolved.is_dir():
        return "static file %s is a directory" % url_path
    suffix = target.suffix.lower()
    allowed = static_suffixes or STATIC_SUFFIXES
    if suffix not in allowed:
        return "static file %s has a wrong file type %s" % (
            url_path,
            suffix or "(none)",
        )
    reason = _content_problem(resolved, suffix)
    if reason:
        return "static file %s %s" % (url_path, reason)
    return None


def read_text_file(
    path: Path,
    root: Path,
    tree_root: Path | None = None,
    label: str | None = None,
) -> tuple[str | None, str | None]:
    """Read one public text file safely. Return (text, problem_line)."""
    path = Path(path)
    display = label or display_path(path, root)
    if not path.exists() and not path.is_symlink():
        return None, "%s: file is missing" % display
    base = Path(tree_root) if tree_root is not None else path.parent
    if path.is_symlink():
        try:
            resolved = path.resolve(strict=True)
        except (OSError, RuntimeError):
            return None, "%s: symlink is broken or loops" % display
        if not _is_within(resolved, base):
            base_name = display_path(base, root)
            return None, "%s: symlink points outside %s" % (display, base_name)
    else:
        resolved = path
    if resolved.is_dir():
        return None, "%s: is not a regular file" % display
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        pass
    elif suffix:
        return None, "%s: has a wrong file type %s" % (display, suffix)
    try:
        info = resolved.stat()
    except OSError:
        return None, "%s: is not readable" % display
    if not stat.S_ISREG(info.st_mode):
        return None, "%s: is not a regular file" % display
    if info.st_size == 0:
        return None, "%s: is empty" % display
    if info.st_size > MAX_PUBLIC_FILE_BYTES:
        return None, "%s: is too large (%d bytes, limit %d)" % (
            display,
            info.st_size,
            MAX_PUBLIC_FILE_BYTES,
        )
    data, problem = _read_bytes(resolved)
    if problem:
        return None, "%s: %s" % (display, problem)
    assert data is not None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, "%s: is not valid UTF-8 text" % display
    if "\x00" in text:
        return None, "%s: contains a NUL character" % display
    return text, None


def public_text_assets(root: Path) -> tuple[list[tuple[str, str]], list[str]]:
    """Return (label, text) for public text assets and any file problems."""
    root = Path(root)
    static = root / "app" / "static"
    assets: list[tuple[str, str]] = []
    problems: list[str] = []
    if not static.is_dir():
        return assets, ["app/static: missing directory"]
    for path in sorted(static.rglob("*")):
        if path.is_dir():
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text, problem = read_text_file(path, root, tree_root=static)
        if problem:
            problems.append(problem)
            continue
        if text is not None:
            relative = "/" + path.relative_to(root / "app").as_posix()
            assets.append(("asset: " + relative, text))
    return assets, sorted(problems)


def template_env_problems(template_env, root: Path) -> list[str]:
    """Return one plain line for each expected template that cannot load."""
    problems: list[str] = []
    for name in EXPECTED_TEMPLATE_FILES:
        try:
            template_env.get_template(name)
        except Exception as error:  # noqa: BLE001 - report plainly
            missing = getattr(error, "name", None) or name
            problems.append(
                "app/templates/%s: could not be read (%s)"
                % (missing, type(error).__name__)
            )
    return sorted(problems)
