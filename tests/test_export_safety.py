"""Adversarial safety tests for both CSV export scripts on temp stores."""
import csv
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
REQUESTS_SCRIPT = ROOT / "scripts" / "export_requests.py"
WAITLIST_SCRIPT = ROOT / "scripts" / "export_waitlist.py"

REQUEST_COLUMNS = (
    "id integer primary key autoincrement, name text not null,"
    " email text not null, repository text not null,"
    " note text not null default '', owner_note text not null default '',"
    " address text not null default '', handled_at text,"
    " created_at text not null, verified integer not null default 1,"
    " mail_status text not null default '',"
    " intake_state text not null default '',"
    " intake_code text not null default '', intake_attempted_at text"
)
REQUEST_REQUIRED = {
    "name": "name text not null",
    "email": "email text not null",
    "repository": "repository text not null",
    "note": "note text not null default ''",
    "created_at": "created_at text not null",
}
WAITLIST_COLUMNS = (
    "id integer primary key autoincrement, email text not null unique,"
    " source text not null default 'landing',"
    " address text not null default '',"
    " created_at text not null default (datetime('now')),"
    " confirmed_at text, token_hash text, token_expires_at text,"
    " token_sent_at text, verified integer not null default 1,"
    " mail_status text not null default ''"
)
SECRET_VALUES = {
    "VACUA_INTAKE_TOKEN": "intake-secret-export-safety-0123456789abcdef",
    "VACUA_OWNER_TOKEN": "owner-secret-export-safety-0123456789abcdef",
    "VACUA_SECRET_KEY": "signing-secret-export-safety-0123456789abcdef",
    "RESEND_API_KEY": "re_export_safety_secret_0123456789",
}


def base_env(db_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite://" + str(db_path)
    env.update(SECRET_VALUES)
    return env


def run_script(script, db_path, *args):
    return subprocess.run(
        [sys.executable, str(script), *map(str, args)],
        cwd=ROOT,
        env=base_env(db_path),
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_requests(db_path, *args):
    return run_script(REQUESTS_SCRIPT, db_path, *args)


def run_waitlist(db_path, *args):
    return run_script(WAITLIST_SCRIPT, db_path, *args)


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


def make_requests_db(path, columns=None):
    with sqlite3.connect(path) as conn:
        conn.execute(
            "create table service_requests (%s)" % (columns or REQUEST_COLUMNS)
        )
    return path


def insert_request(
    conn,
    *,
    name="Sam Reader",
    email="sam@example.com",
    repository="https://example.org/acme/widgets",
    note="Note",
    created_at="2026-01-01T00:00:01+00:00",
    intake_attempted_at=None,
):
    conn.execute(
        "insert into service_requests"
        " (name, email, repository, note, created_at, intake_attempted_at)"
        " values (?, ?, ?, ?, ?, ?)",
        (name, email, repository, note, created_at, intake_attempted_at),
    )


def make_requests_fixture(tmp_path):
    db_path = tmp_path / "requests.db"
    make_requests_db(db_path)
    with sqlite3.connect(db_path) as conn:
        insert_request(conn)
    return db_path


def make_waitlist_db(path):
    with sqlite3.connect(path) as conn:
        conn.execute("create table waitlist (%s)" % WAITLIST_COLUMNS)
    return path


def insert_waitlist(conn, email, created_at, confirmed=True):
    conn.execute(
        "insert into waitlist (email, source, created_at, confirmed_at)"
        " values (?, 'export-test', ?, ?)",
        (email, created_at, created_at if confirmed else None),
    )


def make_waitlist_fixture(tmp_path):
    db_path = tmp_path / "waitlist.db"
    make_waitlist_db(db_path)
    with sqlite3.connect(db_path) as conn:
        insert_waitlist(conn, "safe@example.com", "2026-01-01T00:00:01+00:00")
    return db_path


def assert_one_line(answer, *, returncode=1, needle=None):
    assert answer.returncode == returncode, answer.stdout + answer.stderr
    assert answer.stderr == ""
    lines = answer.stdout.strip().splitlines()
    assert len(lines) == 1, lines
    if needle is not None:
        assert needle.lower() in lines[0].lower(), lines[0]
    return lines[0]


def test_requests_formula_cells_are_prefixed_and_safe_cells_unchanged(tmp_path):
    db_path = tmp_path / "requests.db"
    make_requests_db(db_path)
    with sqlite3.connect(db_path) as conn:
        insert_request(
            conn,
            name="=1+1",
            email="+2+2",
            repository="-3+3",
            note="@4+4",
            created_at="2026-01-01T00:00:01+00:00",
        )
        insert_request(
            conn,
            name="\t=5+5",
            email="\r+6+6",
            repository="\t7+7",
            note="\r8+8",
            created_at="2026-01-01T00:00:02+00:00",
        )
        insert_request(
            conn,
            name="Sam=9+9",
            email="sam+10+10@example.com",
            repository="https://example.org/acme/safe",
            note="safe@note",
            created_at="2026-01-01T00:00:03+00:00",
        )
    target = tmp_path / "requests.csv"

    answer = run_requests(db_path, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    rows = read_csv(target)
    assert rows[1][1:5] == ["'=1+1", "'+2+2", "'-3+3", "'@4+4"]
    assert rows[2][1:5] == ["'=5+5", "'+6+6", "'7+7", "'8+8"]
    assert rows[3][1:5] == [
        "Sam=9+9",
        "sam+10+10@example.com",
        "https://example.org/acme/safe",
        "safe@note",
    ]
    raw = target.read_bytes()
    for raw_cell in (
        b"'=1+1",
        b"'+2+2",
        b"'-3+3",
        b"'@4+4",
        b"'=5+5",
        b"'+6+6",
        b"'7+7",
        b"'8+8",
        b"Sam=9+9",
        b"sam+10+10@example.com",
    ):
        assert raw_cell in raw
    assert b"\t" not in raw


def test_waitlist_formula_emails_are_prefixed_and_safe_email_unchanged(tmp_path):
    db_path = make_waitlist_db(tmp_path / "waitlist.db")
    values = [
        "=1+1",
        "+2+2",
        "-3+3",
        "@4+4",
        "\t=5+5",
        "\r+6+6",
        "safe@example.com",
        "safe+tag@example.com",
    ]
    with sqlite3.connect(db_path) as conn:
        for index, email in enumerate(values, 1):
            insert_waitlist(
                conn,
                email,
                "2026-01-01T00:00:%02d+00:00" % index,
            )
    folder = tmp_path / "exports"
    folder.mkdir()
    target = folder / "waitlist.csv"

    answer = run_waitlist(db_path, folder, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    rows = read_csv(target)
    assert [row[0] for row in rows[1:]] == [
        "'=1+1",
        "'+2+2",
        "'-3+3",
        "'@4+4",
        "'=5+5",
        "'+6+6",
        "safe@example.com",
        "safe+tag@example.com",
    ]
    raw = target.read_bytes()
    for raw_cell in (
        b"'=1+1",
        b"'+2+2",
        b"'-3+3",
        b"'@4+4",
        b"'=5+5",
        b"'+6+6",
        b"safe@example.com",
        b"safe+tag@example.com",
    ):
        assert raw_cell in raw
    assert b"\t" not in raw


def test_requests_control_characters_are_removed_and_note_newline_comma_round_trip(
    tmp_path,
):
    db_path = make_requests_db(tmp_path / "requests.db")
    note = (
        "prefix\x00nul\x0bvertical\x07bell\x1besc suffix\n"
        'line two, comma "quote"'
    )
    expected_note = 'prefixnulverticalbellesc suffix\nline two, comma "quote"'
    with sqlite3.connect(db_path) as conn:
        insert_request(conn, name="Name\x00\x0b", note=note)
    target = tmp_path / "requests.csv"

    answer = run_requests(db_path, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    rows = read_csv(target)
    assert rows[1][1] == "Name"
    assert rows[1][4] == expected_note
    raw = target.read_bytes()
    for bad in (b"\x00", b"\x0b", b"\x07", b"\x1b"):
        assert bad not in raw
    assert (
        b'"prefixnulverticalbellesc suffix\nline two, comma ""quote"""'
        in raw
    )


def test_waitlist_control_characters_are_removed_and_quoted_round_trip(tmp_path):
    db_path = make_waitlist_db(tmp_path / "waitlist.db")
    email = (
        "safe\x00nul\x0bvertical\x07bell\x1besc\n"
        "line,comma@example.com"
    )
    expected = "safenulverticalbellesc\nline,comma@example.com"
    with sqlite3.connect(db_path) as conn:
        insert_waitlist(conn, email, "2026-01-01T00:00:01+00:00")
    folder = tmp_path / "exports"
    folder.mkdir()
    target = folder / "waitlist.csv"

    answer = run_waitlist(db_path, folder, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    rows = read_csv(target)
    assert rows[1][0] == expected
    raw = target.read_bytes()
    for bad in (b"\x00", b"\x0b", b"\x07", b"\x1b"):
        assert bad not in raw
    assert b'"safenulverticalbellesc\nline,comma@example.com"' in raw


def test_requests_long_note_and_maximum_saved_fields_round_trip(tmp_path):
    db_path = make_requests_db(tmp_path / "requests.db")
    long_note = "x" * 100000
    max_name = "N" * 100
    max_email = "e" * 242 + "@example.com"
    max_repository = "r" * 300
    max_note = "n" * 500
    assert len(max_email) == 254
    with sqlite3.connect(db_path) as conn:
        insert_request(
            conn,
            note=long_note,
            created_at="2026-01-01T00:00:01+00:00",
        )
        insert_request(
            conn,
            name=max_name,
            email=max_email,
            repository=max_repository,
            note=max_note,
            created_at="2026-01-01T00:00:02+00:00",
        )
    target = tmp_path / "requests.csv"

    answer = run_requests(db_path, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    rows = read_csv(target)
    assert rows[1][4] == long_note
    assert rows[2][1:5] == [max_name, max_email, max_repository, max_note]


def test_waitlist_long_email_and_maximum_saved_email_round_trip(tmp_path):
    db_path = make_waitlist_db(tmp_path / "waitlist.db")
    max_email = "w" * 242 + "@example.com"
    long_email = "z" * 100000
    assert len(max_email) == 254
    with sqlite3.connect(db_path) as conn:
        insert_waitlist(conn, max_email, "2026-01-01T00:00:01+00:00")
        insert_waitlist(conn, long_email, "2026-01-01T00:00:02+00:00")
    folder = tmp_path / "exports"
    folder.mkdir()
    target = folder / "waitlist.csv"

    answer = run_waitlist(db_path, folder, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    rows = read_csv(target)
    assert rows[1][0] == max_email
    assert rows[2][0] == long_email


def test_requests_out_symlink_inside_app_or_static_is_refused(tmp_path):
    db_path = make_requests_fixture(tmp_path)
    targets = [
        ROOT / "app" / "export-safety-requests.csv",
        ROOT / "app" / "static" / "export-safety-requests.csv",
    ]
    for index, target in enumerate(targets):
        target.unlink(missing_ok=True)
        link = tmp_path / ("app-or-static-link-%d.csv" % index)
        link.symlink_to(target)
        try:
            answer = run_requests(db_path, "--out", link)
            assert_one_line(answer, needle="Refused")
            assert not target.exists()
        finally:
            target.unlink(missing_ok=True)

    for index, link_parent in enumerate((ROOT / "app", ROOT / "app" / "static")):
        outside = tmp_path / ("outside-target-%d.csv" % index)
        link = link_parent / ("export-safety-link-%d.csv" % index)
        link.unlink(missing_ok=True)
        link.symlink_to(outside)
        try:
            answer = run_requests(db_path, "--out", link)
            assert_one_line(answer, needle="Refused")
            assert not outside.exists()
        finally:
            link.unlink(missing_ok=True)
            outside.unlink(missing_ok=True)


def test_requests_note_crlf_newline_round_trips_unchanged(tmp_path):
    db_path = make_requests_db(tmp_path / "requests.db")
    note = "line one\r\nline two, with comma\nline three"
    with sqlite3.connect(db_path) as conn:
        insert_request(conn, note=note)
    target = tmp_path / "requests.csv"

    answer = run_requests(db_path, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert read_csv(target)[1][4] == note


def test_requests_out_existing_directory_is_refused(tmp_path):
    db_path = make_requests_fixture(tmp_path)
    outdir = tmp_path / "outdir"
    outdir.mkdir()

    for extra in ((), ("--force",)):
        answer = run_requests(db_path, "--out", outdir, *extra)
        assert_one_line(answer, needle="directory")
        assert outdir.is_dir()


def test_requests_read_only_folder_leaves_no_partial_file(tmp_path):
    db_path = make_requests_fixture(tmp_path)
    locked = tmp_path / "locked"
    locked.mkdir()
    target = locked / "requests.csv"
    locked.chmod(0o500)
    try:
        answer = run_requests(db_path, "--out", target)
        assert_one_line(answer, needle="could not write")
        assert not target.exists()
        assert list(locked.iterdir()) == []
    finally:
        locked.chmod(0o700)

    existing = locked / "requests.csv"
    existing.write_text("older copy\n", encoding="utf-8")
    locked.chmod(0o500)
    try:
        answer = run_requests(db_path, "--out", target, "--force")
        assert_one_line(answer, needle="could not write")
        assert existing.read_text(encoding="utf-8") == "older copy\n"
        assert [path.name for path in locked.iterdir()] == ["requests.csv"]
    finally:
        locked.chmod(0o700)


def test_waitlist_symlink_into_app_or_static_is_refused(tmp_path):
    db_path = make_waitlist_fixture(tmp_path)
    folder = tmp_path / "exports"
    folder.mkdir()
    target = (
        ROOT / "app" / "static" / ("export-safety-waitlist-%s.csv" % tmp_path.name)
    )
    target.unlink(missing_ok=True)
    link = folder / "link.csv"
    link.symlink_to(target)
    try:
        answer = run_waitlist(db_path, folder, link)
        assert_one_line(answer, needle="Refused")
        assert not target.exists()
    finally:
        target.unlink(missing_ok=True)

    base_link = tmp_path / "static-folder-link"
    base_link.symlink_to(ROOT / "app" / "static", target_is_directory=True)
    target.unlink(missing_ok=True)
    try:
        answer = run_waitlist(db_path, base_link, target.name)
        assert_one_line(answer, needle="Refused")
        assert not target.exists()
    finally:
        target.unlink(missing_ok=True)


def test_waitlist_existing_directory_is_refused(tmp_path):
    db_path = make_waitlist_fixture(tmp_path)
    folder = tmp_path / "exports"
    folder.mkdir()
    outdir = folder / "outdir"
    outdir.mkdir()

    for extra in ((), ("--overwrite",)):
        answer = run_waitlist(db_path, folder, outdir, *extra)
        assert_one_line(answer, needle="directory")
        assert outdir.is_dir()


def test_waitlist_read_only_folder_leaves_no_partial_file(tmp_path):
    db_path = make_waitlist_fixture(tmp_path)
    folder = tmp_path / "exports"
    locked = folder / "locked"
    locked.mkdir(parents=True)
    target = locked / "waitlist.csv"
    locked.chmod(0o500)
    try:
        answer = run_waitlist(db_path, folder, target)
        assert_one_line(answer, needle="could not write")
        assert not target.exists()
        assert list(locked.iterdir()) == []
    finally:
        locked.chmod(0o700)

    existing = locked / "waitlist.csv"
    existing.write_text("older copy\n", encoding="utf-8")
    locked.chmod(0o500)
    try:
        answer = run_waitlist(db_path, folder, target, "--overwrite")
        assert_one_line(answer, needle="could not write")
        assert existing.read_text(encoding="utf-8") == "older copy\n"
        assert [path.name for path in locked.iterdir()] == ["waitlist.csv"]
    finally:
        locked.chmod(0o700)


@pytest.mark.parametrize("missing", sorted(REQUEST_REQUIRED))
def test_requests_missing_required_column_is_refused_with_no_file(tmp_path, missing):
    columns = ["id integer primary key autoincrement"]
    columns.extend(
        definition
        for name, definition in REQUEST_REQUIRED.items()
        if name != missing
    )
    db_path = make_requests_db(
        tmp_path / ("missing-%s.db" % missing), ", ".join(columns)
    )
    present = [name for name in REQUEST_REQUIRED if name != missing]
    placeholders = ", ".join("?" for _ in present)
    values = []
    for name in present:
        if name == "created_at":
            values.append("2026-01-01T00:00:01+00:00")
        elif name == "note":
            values.append("Note")
        elif name == "email":
            values.append("sam@example.com")
        elif name == "repository":
            values.append("https://example.org/acme/widgets")
        else:
            values.append("Sam Reader")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "insert into service_requests (%s) values (%s)"
            % (", ".join(present), placeholders),
            values,
        )
    target = tmp_path / "requests.csv"

    answer = run_requests(db_path, target)

    line = assert_one_line(answer, needle=missing)
    assert "missing" in line.lower()
    assert not target.exists()


@pytest.mark.parametrize(
    "column, created_at, attempted_at",
    [
        ("created_at", "not-a-time", None),
        ("intake_attempted_at", "2026-01-01T00:00:01+00:00", "not-a-time"),
    ],
)
def test_requests_invalid_time_is_refused_with_no_file(
    tmp_path, column, created_at, attempted_at
):
    db_path = tmp_path / ("bad-%s.db" % column)
    make_requests_db(db_path)
    with sqlite3.connect(db_path) as conn:
        insert_request(
            conn,
            created_at=created_at,
            intake_attempted_at=attempted_at,
        )
    target = tmp_path / "requests.csv"

    answer = run_requests(db_path, target)

    line = assert_one_line(answer, needle=column)
    assert "invalid" in line.lower()
    assert not target.exists()


def test_waitlist_unparseable_time_is_written_as_safe_text(tmp_path):
    db_path = make_waitlist_db(tmp_path / "waitlist.db")
    with sqlite3.connect(db_path) as conn:
        insert_waitlist(conn, "safe@example.com", "=1+1")
    folder = tmp_path / "exports"
    folder.mkdir()
    target = folder / "waitlist.csv"

    answer = run_waitlist(db_path, folder, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    rows = read_csv(target)
    assert rows[1][1] == "'=1+1"
    assert b"'=1+1" in target.read_bytes()


def test_waitlist_unreadable_store_and_missing_email_are_refused_with_no_file(tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    target = folder / "waitlist.csv"

    encrypted = tmp_path / "encrypted.db"
    encrypted.write_bytes(b"not a readable sqlite store")
    answer = run_waitlist(encrypted, folder, target)
    assert_one_line(answer, needle="could not read the waitlist database")
    assert not target.exists()

    no_email = tmp_path / "no-email.db"
    with sqlite3.connect(no_email) as conn:
        conn.execute(
            "create table waitlist ("
            "id integer primary key autoincrement,"
            " source text not null default 'landing',"
            " created_at text not null default (datetime('now')),"
            " confirmed_at text)"
        )
    answer = run_waitlist(no_email, folder, target)
    assert_one_line(answer, needle="could not read the waitlist database")
    assert not target.exists()


def assert_no_secrets(text, env, db_path):
    values = [
        *SECRET_VALUES.values(),
        env["DATABASE_URL"],
        str(db_path),
    ]
    for value in values:
        if value:
            assert value not in text, value


def test_requests_refusal_paths_leak_no_environment_or_database_value(tmp_path):
    db_path = make_requests_fixture(tmp_path)
    env = base_env(db_path)

    existing = tmp_path / "existing.csv"
    existing.write_text("older copy\n", encoding="utf-8")
    refusals = []

    refusals.append(run_requests(db_path, existing))

    app_target = ROOT / "app" / "export-safety-secret.csv"
    app_target.unlink(missing_ok=True)
    refusals.append(run_requests(db_path, app_target))
    assert not app_target.exists()

    outdir = tmp_path / "outdir"
    outdir.mkdir()
    refusals.append(run_requests(db_path, "--out", outdir))

    bad_store = tmp_path / "bad.db"
    bad_store.write_bytes(b"not a readable sqlite store")
    bad_env = base_env(bad_store)
    bad_target = tmp_path / "bad.csv"
    refusals.append(run_requests(bad_store, bad_target))

    missing_db = make_requests_db(
        tmp_path / "missing.db",
        "id integer primary key autoincrement, name text not null,"
        " repository text not null, note text not null default '',"
        " created_at text not null",
    )
    with sqlite3.connect(missing_db) as conn:
        conn.execute(
            "insert into service_requests"
            " (name, repository, note, created_at)"
            " values ('Sam', 'https://example.org/x', 'Note', '2026-01-01')"
        )
    refusals.append(run_requests(missing_db, tmp_path / "missing.csv"))

    for answer in refusals:
        assert answer.returncode == 1, answer.stdout + answer.stderr
        assert answer.stderr == ""
        assert len(answer.stdout.strip().splitlines()) == 1
        assert_no_secrets(answer.stdout + answer.stderr, env, db_path)
        assert_no_secrets(answer.stdout + answer.stderr, bad_env, bad_store)
        assert no_file_contains_secrets(
            [existing, bad_target, tmp_path / "missing.csv"], env, db_path
        )

    success_target = tmp_path / "requests.csv"
    answer = run_requests(db_path, success_target)
    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert no_file_contains_secrets(
        [success_target], env, db_path
    )


def no_file_contains_secrets(paths, env, db_path):
    for path in paths:
        if path.exists() and path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            assert_no_secrets(text, env, db_path)
    return True


def test_waitlist_refusal_paths_leak_no_environment_or_database_value(tmp_path):
    db_path = make_waitlist_fixture(tmp_path)
    env = base_env(db_path)
    folder = tmp_path / "exports"
    folder.mkdir()
    target = folder / "waitlist.csv"
    existing = folder / "existing.csv"
    existing.write_text("older copy\n", encoding="utf-8")
    outdir = folder / "outdir"
    outdir.mkdir()

    locked = folder / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        refusals = [
            run_waitlist(db_path, folder, existing),
            run_waitlist(db_path, folder, outdir),
            run_waitlist(db_path, folder, tmp_path / "outside.csv"),
            run_waitlist(db_path, folder, locked / "waitlist.csv"),
        ]
    finally:
        locked.chmod(0o700)

    encrypted = tmp_path / "encrypted.db"
    encrypted.write_bytes(b"not a readable sqlite store")
    bad_env = base_env(encrypted)
    refusals.append(run_waitlist(encrypted, folder, target))

    for answer in refusals:
        assert answer.returncode == 1, answer.stdout + answer.stderr
        assert answer.stderr == ""
        assert len(answer.stdout.strip().splitlines()) == 1
        assert_no_secrets(answer.stdout + answer.stderr, env, db_path)
        assert_no_secrets(answer.stdout + answer.stderr, bad_env, encrypted)
        assert no_file_contains_secrets(
            [existing, target, tmp_path / "outside.csv"], env, db_path
        )
        assert not target.exists()
        assert not (tmp_path / "outside.csv").exists()
        assert list(locked.iterdir()) == []
