from pathlib import Path
import shutil
import subprocess

import pytest


NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="Node.js is not installed")
def test_dashboard_resnapshots_without_losing_inflight_updates() -> None:
    harness = Path(__file__).with_name("dashboard_reconnect.mjs")
    subprocess.run(
        [NODE, str(harness)],
        cwd=Path(__file__).parents[1],
        check=True,
        capture_output=True,
        text=True,
    )
