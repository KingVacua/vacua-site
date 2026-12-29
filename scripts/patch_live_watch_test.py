from pathlib import Path

p = Path("tests/test_live_watch.py")
s = p.read_text(encoding="utf-8")
old = '''            if path.name == "heal-schedules.yml" and job_name == "heal":
                assert job_permissions == heal_permissions, (
                    path.name,
                    job_name,
                    job_permissions,
                )
                continue
'''
new = old + '''            if path.name == "heal-backstop.yml":
                assert job_name == "backstop", (path.name, job_name)
                assert job_permissions == {"actions": "write"}, (
                    path.name,
                    job_name,
                    job_permissions,
                )
                continue
'''
if new not in s:
    assert old in s
    p.write_text(s.replace(old, new), encoding="utf-8")
