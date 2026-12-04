import shutil
import subprocess
from pathlib import Path

import pytest


def test_cloudflare_worker_security_suite():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js runtime not installed")

    script = Path(__file__).resolve().parent / "test_worker_security.mjs"
    proc = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"Worker security test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "WORKER_SECURITY_CHECKS_OK" in proc.stdout
