"""Tests and break cases for the public accessibility checker."""
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "a11y_check.py"
STYLE = ROOT / "app" / "static" / "style.css"
TOKENS = ROOT / "app" / "static" / "css" / "tokens.css"


def load_checker():
    spec = importlib.util.spec_from_file_location("a11y_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


a11y_check = load_checker()

CLEAN_PAGE = """<!doctype html>
<html lang="en">
<head><title>Test page</title></head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header>
  <nav aria-label="Main"><a href="/">Home</a></nav>
</header>
<main id="main" tabindex="-1">
  <h1>Page title</h1>
  <h2>Section</h2>
  <img src="/static/preview.png" alt="A doorway">
  <form method="post" action="/join">
    <p class="error" id="signup-error" role="alert" aria-live="assertive">That email looks wrong. Check it and try again.</p>
    <label for="email">Your email</label>
    <p class="hint" id="email-hint">I send one mail to confirm your address.</p>
    <input id="email" name="email" type="email" aria-describedby="email-hint signup-error">
    <label for="person-check">What color is the sky?</label>
    <p class="hint" id="person-check-hint">Type your answer.</p>
    <input id="person-check" name="person_check" type="text" aria-describedby="person-check-hint">
    <p class="form-message" id="signup-message" role="status" aria-live="polite" aria-atomic="true"></p>
    <button type="submit">Join the list</button>
    <a href="/">Home</a>
  </form>
  <textarea id="note" aria-label="Note"></textarea>
  <select id="pick" aria-label="Pick one"><option>One</option></select>
  <section class="join done" role="status" aria-live="polite">
    <h2>Done</h2>
    <p>Saved.</p>
  </section>
</main>
<footer><p>Site</p></footer>
</body>
</html>
"""

ERROR_TAG = (
    '    <p class="error" id="signup-error" role="alert" aria-live="assertive">'
    "That email looks wrong. Check it and try again.</p>"
)
ERROR_LINE = ERROR_TAG + "\n"


def findings(html, kind="page"):
    page = a11y_check.Page("page: test", "/", html, kind)
    return a11y_check.check_page(page)


def test_a_clean_page_passes():
    assert findings(CLEAN_PAGE) == []
    assert findings(CLEAN_PAGE, "refusal") == []
    assert findings(CLEAN_PAGE, "status") == []


def test_missing_lang_attribute_fails():
    broken = CLEAN_PAGE.replace('<html lang="en">', "<html>")

    found = findings(broken)

    assert any("lang attribute" in item for item in found), found


def test_skipped_heading_level_fails():
    broken = CLEAN_PAGE.replace("<h2>Section</h2>", "<h3>Section</h3>")

    found = findings(broken)

    assert any("heading level skips from h1 to h3" in item for item in found), found


def test_missing_or_empty_main_heading_fails():
    assert any("no main heading" in item for item in findings(CLEAN_PAGE.replace("<h1>Page title</h1>", "")))
    two = CLEAN_PAGE.replace("<h2>Section</h2>", "<h1>Second main</h1>")
    assert any("2 main headings" in item for item in findings(two))


def test_image_without_alt_fails_and_empty_alt_needs_decoration():
    missing = CLEAN_PAGE.replace(
        '<img src="/static/preview.png" alt="A doorway">',
        '<img src="/static/preview.png">',
    )
    empty = CLEAN_PAGE.replace(
        '<img src="/static/preview.png" alt="A doorway">',
        '<img src="/static/preview.png" alt="">',
    )
    decorative = CLEAN_PAGE.replace(
        '<img src="/static/preview.png" alt="A doorway">',
        '<img src="/static/preview.png" alt="" role="presentation">',
    )

    assert any("no alt attribute" in item for item in findings(missing))
    assert any("empty alt but is not marked as decoration" in item for item in findings(empty))
    assert findings(decorative) == []


def test_missing_label_on_any_field_type_fails():
    no_input_label = CLEAN_PAGE.replace(
        '<label for="email">Your email</label>',
        "<label>Your email</label>",
    )
    no_textarea_label = CLEAN_PAGE.replace(
        '<textarea id="note" aria-label="Note"></textarea>',
        '<textarea id="note"></textarea>',
    )
    no_select_label = CLEAN_PAGE.replace(
        '<select id="pick" aria-label="Pick one">',
        '<select id="pick">',
    )

    assert any("input has no label" in item for item in findings(no_input_label))
    assert any("textarea has no label" in item for item in findings(no_textarea_label))
    assert any("select has no label" in item for item in findings(no_select_label))


def test_control_without_accessible_name_fails():
    no_button_name = CLEAN_PAGE.replace(
        '<button type="submit">Join the list</button>',
        '<button type="submit"></button>',
    )
    no_link_name = CLEAN_PAGE.replace(
        '<a href="/">Home</a>',
        '<a href="/"></a>',
    )
    titled = CLEAN_PAGE.replace(
        '<a href="/">Home</a>',
        '<a href="/" title="Home page"></a>',
    )

    assert any("button has no accessible name" in item for item in findings(no_button_name))
    assert any("link has no accessible name" in item for item in findings(no_link_name))
    assert findings(titled) == []


def test_positive_tabindex_fails():
    broken = CLEAN_PAGE.replace(
        '<button type="submit">Join the list</button>',
        '<button type="submit" tabindex="1">Join the list</button>',
    )

    found = findings(broken)

    assert any("positive tabindex 1" in item for item in found), found


def test_click_handler_without_keyboard_reach_fails():
    broken = CLEAN_PAGE.replace(
        "  <section class=\"join done\"",
        '  <div onclick="openMenu()">Open menu</div>\n  <section class="join done"',
    )
    native = CLEAN_PAGE.replace(
        '<button type="submit">Join the list</button>',
        '<button type="submit" onclick="go()">Join the list</button>',
    )
    reachable = CLEAN_PAGE.replace(
        "  <section class=\"join done\"",
        '  <div onclick="openMenu()" tabindex="0">Open menu</div>\n  <section class="join done"',
    )

    assert any("onclick but no keyboard reach" in item for item in findings(broken))
    assert findings(native) == []
    assert findings(reachable) == []


def test_missing_skip_link_and_extra_main_landmark_fail():
    no_skip = CLEAN_PAGE.replace(
        '<a class="skip" href="#main">Skip to content</a>', ""
    )
    two_mains = CLEAN_PAGE.replace("</main>", "</main>\n<main id=\"other\"></main>")

    assert any("no skip link to main content" in item for item in findings(no_skip))
    assert any("2 main landmarks" in item for item in findings(two_mains))


def test_refusal_state_with_no_plain_error_text_fails():
    missing = CLEAN_PAGE.replace(ERROR_LINE, "")
    empty = CLEAN_PAGE.replace(
        ERROR_TAG,
        '<p class="error" id="signup-error" role="alert" aria-live="assertive">ERR_400</p>',
    )
    moved = CLEAN_PAGE.replace(ERROR_LINE, "").replace(
        "</form>",
        '  <p class="error" id="signup-error" role="alert" aria-live="assertive">'
        "That email looks wrong. Check it and try again.</p>\n  </form>",
    )

    for broken in (missing, empty, moved):
        found = findings(broken, "refusal")
        assert any("no plain error text beside a field or at the top of the form" in item for item in found), found


def test_status_page_without_live_region_fails():
    no_live = CLEAN_PAGE.replace(
        'role="status" aria-live="polite"', ""
    ).replace('role="alert" aria-live="assertive"', "")
    role_only = CLEAN_PAGE.replace(
        'role="status" aria-live="polite"', 'role="status"'
    )
    no_error_live = CLEAN_PAGE.replace(
        'role="alert" aria-live="assertive"', ""
    )

    assert any("status state has no visible live region" in item for item in findings(no_live, "status"))
    assert any("role=status has no aria-live setting" in item for item in findings(role_only))
    assert any("message area needs a role and aria-live region" in item for item in findings(no_error_live))


def test_low_contrast_css_pair_fails_and_real_css_passes():
    assert a11y_check.check_css() == []
    css = TOKENS.read_text(encoding="utf-8") + "\n" + STYLE.read_text(encoding="utf-8")
    broken = css.replace("--muted: #9aa0ad;", "--muted: #30343b;")

    found = a11y_check.check_css(broken)

    assert found, "a dark quiet text colour should fail contrast"
    assert any("FAIL: contrast" in item for item in found), found
    assert any("required=4.5" in item for item in found), found


def test_plain_refusal_answer_needs_plain_error_text():
    broken = [
        a11y_check.FormAnswer("answer: empty", "", 400, "text/plain", "refusal"),
        a11y_check.FormAnswer("answer: code", "ERR_400", 400, "text/plain", "refusal"),
        a11y_check.FormAnswer(
            "answer: markup",
            "<p>That email looks wrong. Check it and try again.</p>",
            400,
            "text/plain",
            "refusal",
        ),
    ]
    good = a11y_check.FormAnswer(
        "answer: good",
        "That email looks wrong. Check it and try again.",
        400,
        "text/plain",
        "refusal",
    )

    found = a11y_check.check_answers(broken)

    assert any("answer: empty" in item and "no visible text" in item for item in found), found
    assert any("answer: code" in item and "no plain error text" in item for item in found), found
    assert any("answer: markup" in item and "markup" in item for item in found), found
    assert a11y_check.check_answer(good) == []


def test_missing_landmarks_fail():
    for start, end, tag in (
        ("<header>", "</header>", "header"),
        ('<nav aria-label="Main">', "</nav>", "nav"),
        ("<footer>", "</footer>", "footer"),
    ):
        broken = CLEAN_PAGE.replace(start, "").replace(end, "")
        found = findings(broken)
        assert any("%s landmarks" % tag in item for item in found), (tag, found)


def test_missing_empty_or_weak_title_fails():
    assert any("no title" in item for item in findings(
        CLEAN_PAGE.replace("<title>Test page</title>", "")
    ))
    assert any("title is empty" in item for item in findings(
        CLEAN_PAGE.replace("<title>Test page</title>", "<title></title>")
    ))
    assert any("not descriptive" in item for item in findings(
        CLEAN_PAGE.replace("<title>Test page</title>", "<title>Site</title>")
    ))


def test_invalid_lang_tag_fails():
    broken = CLEAN_PAGE.replace('lang="en"', 'lang="not a tag"')
    assert any("not a valid language tag" in item for item in findings(broken))


def test_signup_form_needs_hint_linked_error_live_area_and_visible_label():
    no_hint = CLEAN_PAGE.replace(
        '    <p class="hint" id="email-hint">I send one mail to confirm your address.</p>\n',
        "",
    )
    assert any("has no visible hint" in item for item in findings(no_hint))
    no_error_id = CLEAN_PAGE.replace('id="signup-error" ', "")
    assert any("error message has no id" in item for item in findings(no_error_id))
    not_tied = CLEAN_PAGE.replace(
        'aria-describedby="email-hint signup-error"',
        'aria-describedby="email-hint"',
    )
    assert any("not tied to field" in item for item in findings(not_tied))
    no_live = CLEAN_PAGE.replace(
        '    <p class="form-message" id="signup-message" role="status" aria-live="polite" aria-atomic="true"></p>\n',
        "",
    )
    assert any("no live message area" in item for item in findings(no_live))
    placeholder_only = CLEAN_PAGE.replace(
        '<label for="email">Your email</label>',
        "",
    ).replace(
        'type="email"',
        'type="email" placeholder="Your email"',
    )
    assert any("uses a placeholder instead of a visible label" in item for item in findings(placeholder_only))


def test_ambiguous_link_text_fails():
    broken = CLEAN_PAGE.replace('<a href="/">Home</a>', '<a href="/">click here</a>')
    assert any("not meaningful out of context" in item for item in findings(broken))


def test_negative_tabindex_on_control_fails():
    broken = CLEAN_PAGE.replace(
        '<button type="submit">Join the list</button>',
        '<button type="submit" tabindex="-1">Join the list</button>',
    )
    assert any("negative tabindex -1" in item for item in findings(broken))


def test_light_theme_reduced_motion_and_skip_focus_rules_fail():
    css = TOKENS.read_text(encoding="utf-8") + "\n" + STYLE.read_text(encoding="utf-8")
    no_light = css.replace("prefers-color-scheme: light", "prefers-color-scheme: dark")
    assert any("no light colour theme" in item for item in a11y_check.check_css(no_light))
    low_light = css.replace("--muted: #4a4f5c;", "--muted: #d0d0d0;")
    assert any(
        "light:" in item and "contrast" in item for item in a11y_check.check_css(low_light)
    )
    no_motion = css.replace("prefers-reduced-motion: reduce", "prefers-reduced-motion: no-preference")
    assert any("reduced-motion rule" in item for item in a11y_check.check_css(no_motion))
    no_skip_focus = css.replace(".skip:focus", ".skip:not-focus")
    assert any(".skip:focus" in item for item in a11y_check.check_css(no_skip_focus))


def test_large_text_needs_three_to_one():
    assert a11y_check._required_ratio(24, 400) == 3.0
    assert a11y_check._required_ratio(18.66, 700) == 3.0
    assert a11y_check._required_ratio(22, 650) == 4.5
    assert a11y_check._required_ratio(17, 400) == 4.5


def test_real_site_passes_with_broad_coverage():
    answer = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert answer.stdout.startswith("PASS:"), answer.stdout
    assert "FAIL" not in answer.stdout
    match = re.search(
        r"PASS: (\d+) pages, (\d+) form answers and (\d+) colour pairs checked",
        answer.stdout,
    )
    assert match, answer.stdout
    assert int(match.group(1)) >= 25
    assert int(match.group(2)) >= 12
    assert int(match.group(3)) >= 20
