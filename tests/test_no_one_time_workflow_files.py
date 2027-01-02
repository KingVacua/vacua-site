"""Guard against one-time apply or patch workflow files returning."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_DIR = ROOT / ".github" / "workflows"


def test_no_one_time_apply_or_patch_workflow_files():
    bad = []
    for path in WORKFLOW_DIR.glob("*.yml"):
        name = path.name.lower()
        if (
            "apply" in name
            or "patch" in name
            or name.startswith("_tmp")
            or "tmp-" in name
        ):
            bad.append(path.name)
    assert bad == [], "one-time apply or patch workflow files found: %s" % bad
