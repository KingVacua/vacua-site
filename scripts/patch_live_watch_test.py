from pathlib import Path

p = Path("tests/test_live_watch.py")
s = p.read_text(encoding="utf-8")
old = 'assert job_permissions == {"actions": "write"}, ('
new = 'assert job_permissions == {"contents": "read", "actions": "write"}, ('
if new not in s:
    assert old in s
    p.write_text(s.replace(old, new), encoding="utf-8")
