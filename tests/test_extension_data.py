import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "export_extension_data.py"
spec = importlib.util.spec_from_file_location("export_extension_data", SCRIPT)
export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export)


@pytest.mark.parametrize(
    ("path", "build"),
    [
        (export.SHARED_PATH, export.build_shared),
        (export.GOLDEN_PATH, export.build_golden),
    ],
    ids=["shared", "golden"],
)
def test_extension_data_is_current(path, build):
    # The extension runs the same rubric in direct mode; a prompt or weight change
    # must reach it. Regenerate with: uv run python scripts/export_extension_data.py
    assert path.read_text(encoding="utf-8") == export.render(build()), (
        f"{path.name} is stale"
    )
