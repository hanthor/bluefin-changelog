"""Tests for install.sh (venv creation, shebang rewrite, install location).

Run with: python3 -m unittest discover -s tests -v
No network access: `python3` is replaced by a stub on PATH that fakes
`python3 -m venv DIR` and a `pip` that only records its arguments.
"""

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
INSTALL = REPO / "install.sh"
SCRIPT = REPO / "bluefin-changelog"

# Fake python3: `-m venv DIR` creates DIR/bin/pip, which logs its arguments
# to $FAKE_PIP_LOG. VENV_FAIL=1 makes the venv step exit non-zero.
FAKE_PYTHON = """#!/bin/bash
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then
    [ "${VENV_FAIL:-}" = "1" ] && exit 3
    mkdir -p "$3/bin"
    printf '#!/bin/bash\\necho "$@" >> "$FAKE_PIP_LOG"\\n' > "$3/bin/pip"
    chmod +x "$3/bin/pip"
    exit 0
fi
exit 1
"""


class InstallScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        stubs = self.tmp / "stubs"
        stubs.mkdir()
        py = stubs / "python3"
        py.write_text(FAKE_PYTHON)
        py.chmod(0o755)
        self.pip_log = self.tmp / "pip.log"
        self.venv = self.home / ".local/share/bluefin-changelog-venv"
        self.installed = self.home / ".local/bin/bluefin-changelog"
        self.stubs = stubs

    def run_install(self, script=INSTALL, **extra_env):
        env = {
            "HOME": str(self.home),
            "PATH": f"{self.stubs}:/usr/bin:/bin",
            "FAKE_PIP_LOG": str(self.pip_log),
        }
        env.update(extra_env)
        return subprocess.run(
            ["bash", str(script)], env=env, capture_output=True, text=True
        )

    def test_installs_executable_into_local_bin(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.installed.is_file())
        self.assertTrue(self.installed.stat().st_mode & stat.S_IXUSR)
        self.assertIn(f"Installed to {self.installed}", result.stdout)
        self.assertIn(f"Make sure {self.home}/.local/bin is in your PATH.", result.stdout)

    def test_shebang_points_at_venv_python(self):
        self.run_install()
        lines = self.installed.read_text().splitlines()
        self.assertEqual(lines[0], f"#!{self.venv}/bin/python3")

    def test_body_is_copied_unchanged_after_shebang(self):
        self.run_install()
        original = SCRIPT.read_text().splitlines()
        installed = self.installed.read_text().splitlines()
        self.assertEqual(installed[1:], original[1:])
        self.assertEqual(len(installed), len(original))

    def test_installs_rich_quietly_with_venv_pip(self):
        self.run_install()
        self.assertEqual(self.pip_log.read_text().split("\n")[0], "install --quiet rich")

    def test_rerun_overwrites_existing_install(self):
        self.installed.parent.mkdir(parents=True)
        self.installed.write_text("stale\n")
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("stale", self.installed.read_text())

    def test_source_is_resolved_next_to_install_sh(self):
        # install.sh reads "$(dirname "$0")/bluefin-changelog", not the cwd copy.
        copy = self.tmp / "copy"
        copy.mkdir()
        shutil.copy(INSTALL, copy / "install.sh")
        (copy / "bluefin-changelog").write_text("#!/usr/bin/env python3\nprint('copy')\n")
        result = self.run_install(script=copy / "install.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("print('copy')", self.installed.read_text())

    def test_venv_failure_aborts_before_installing(self):
        result = self.run_install(VENV_FAIL="1")
        self.assertEqual(result.returncode, 3)
        self.assertFalse(self.installed.exists())
        self.assertNotIn("Installed to", result.stdout)


if __name__ == "__main__":
    unittest.main()
