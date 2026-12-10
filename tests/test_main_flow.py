"""Tests for the CLI orchestration: parse_args, get_bootc_status and main().

Run with: python3 -m unittest discover -s tests -v
(needs the `rich` package the script imports; no network, no bootc).
"""

import importlib.machinery
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rich.console import Console

SCRIPT = Path(__file__).resolve().parent.parent / "bluefin-changelog"

loader = importlib.machinery.SourceFileLoader("bluefin_changelog_main", str(SCRIPT))
spec = importlib.util.spec_from_loader("bluefin_changelog_main", loader)
bc = importlib.util.module_from_spec(spec)
loader.exec_module(bc)

DAKOTA_BODY = """\
## Key component versions

| Component | Version | Change |
|---|---|---|
| kernel | `6.12.1` | updated |

**1 package updated**
"""

LTS_BODY = """\
## 📦 bluefin Packages

### 🔄 Changed

| Package | Version |
|---|---|
| bash | 5.1 ➡️ 5.2 |
"""

DAKOTA_OLD = {"tag_name": "2026-05-01-aaaaaa", "published_at": "2026-05-01T00:00:00Z",
              "body": "", "assets_url": "x"}
DAKOTA_NEW = {"tag_name": "2026-05-05-bbbbbb", "published_at": "2026-05-05T00:00:00Z",
              "body": DAKOTA_BODY, "assets_url": "y"}
LTS_OLD = {"tag_name": "lts.20260501", "published_at": "2026-05-01T00:00:00Z", "body": ""}
LTS_NEW = {"tag_name": "lts.20260505", "published_at": "2026-05-05T00:00:00Z",
           "body": LTS_BODY}


def bootc_status(image, staged=True, booted_ts="2026-05-01T10:00:00Z",
                 staged_ts="2026-05-05T10:00:00Z"):
    def entry(ts, digest):
        return {"image": {"image": {"image": image}, "timestamp": ts,
                          "imageDigest": "sha256:" + digest}}
    status = {"booted": entry(booted_ts, "a" * 64)}
    if staged:
        status["staged"] = entry(staged_ts, "b" * 64)
    return {"status": status}


class MainHarness(unittest.TestCase):
    def run_main(self, argv, *, releases=(), status=None, sboms=(None, None)):
        """Run main() with argv; return (exit_code, output, mocks)."""
        buf = io.StringIO()
        sbom_iter = iter(sboms)
        patches = {
            "Console": mock.patch.object(
                bc, "Console", lambda: Console(file=buf, width=200, color_system=None)),
            "fetch_releases": mock.patch.object(
                bc, "fetch_releases", return_value=list(releases)),
            "get_bootc_status": mock.patch.object(
                bc, "get_bootc_status", return_value=status),
            "download_sbom": mock.patch.object(
                bc, "download_sbom", side_effect=lambda r: next(sbom_iter)),
            "generate_html": mock.patch.object(
                bc, "generate_html", return_value="OUT.html"),
            "Popen": mock.patch.object(bc.subprocess, "Popen"),
        }
        mocks = {k: p.start() for k, p in patches.items()}
        self.addCleanup(mock.patch.stopall)
        code = None
        with mock.patch.object(sys, "argv", ["bluefin-changelog", *argv]):
            try:
                bc.main()
            except SystemExit as e:
                code = e.code
        return code, buf.getvalue(), mocks


class ParseArgsTests(unittest.TestCase):
    def parse(self, *argv):
        with mock.patch.object(sys, "argv", ["bluefin-changelog", *argv]):
            return bc.parse_args()

    def test_defaults(self):
        a = self.parse()
        self.assertIsNone(a.html)
        self.assertFalse(a.open)
        self.assertIsNone(a.from_tag)
        self.assertIsNone(a.to_tag)

    def test_all_flags(self):
        a = self.parse("--html", "o.html", "--open", "--from", "lts.1", "--to", "lts.2")
        self.assertEqual((a.html, a.open, a.from_tag, a.to_tag),
                         ("o.html", True, "lts.1", "lts.2"))


class GetBootcStatusTests(unittest.TestCase):
    def test_parses_json_and_invokes_sudo_bootc(self):
        done = subprocess.CompletedProcess([], 0, stdout='{"status": {"x": 1}}', stderr="")
        with mock.patch.object(bc.subprocess, "run", return_value=done) as run:
            self.assertEqual(bc.get_bootc_status(), {"status": {"x": 1}})
        self.assertEqual(run.call_args.args[0],
                         ["sudo", "bootc", "status", "--format", "json"])

    def test_nonzero_exit_reports_error_and_exits_1(self):
        done = subprocess.CompletedProcess([], 1, stdout="", stderr="boom")
        err = io.StringIO()
        with mock.patch.object(bc.subprocess, "run", return_value=done), \
                mock.patch.object(sys, "stderr", err):
            with self.assertRaises(SystemExit) as cm:
                bc.get_bootc_status()
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("could not run 'sudo bootc status'", err.getvalue())


class SimulationModeTests(MainHarness):
    def test_from_without_to_exits_1(self):
        code, out, m = self.run_main(["--from", "lts.20260501"])
        self.assertEqual(code, 1)
        self.assertIn("--from and --to must be used together", out)
        m["fetch_releases"].assert_not_called()
        m["get_bootc_status"].assert_not_called()

    def test_to_without_from_exits_1(self):
        code, out, _ = self.run_main(["--to", "lts.20260505"])
        self.assertEqual(code, 1)
        self.assertIn("--from and --to must be used together", out)

    def test_undetectable_variant_exits_1(self):
        code, out, m = self.run_main(["--from", "v1", "--to", "v2"])
        self.assertEqual(code, 1)
        self.assertIn("Cannot detect variant from tags", out)
        m["fetch_releases"].assert_not_called()

    def test_variant_falls_back_to_from_tag(self):
        code, out, _ = self.run_main(
            ["--from", "lts.20260501", "--to", "weird"], releases=[LTS_OLD, LTS_NEW])
        self.assertEqual(code, 1)
        self.assertIn("Release not found: weird", out)
        self.assertIn("Bluefin LTS", out)

    def test_missing_from_release_exits_1(self):
        code, out, _ = self.run_main(
            ["--from", "lts.20260401", "--to", "lts.20260505"], releases=[LTS_NEW])
        self.assertEqual(code, 1)
        self.assertIn("Release not found: lts.20260401", out)

    def test_missing_to_release_exits_1(self):
        code, out, _ = self.run_main(
            ["--from", "lts.20260501", "--to", "lts.20260601"], releases=[LTS_OLD])
        self.assertEqual(code, 1)
        self.assertIn("Release not found: lts.20260601", out)

    def test_lts_success_shows_changes_and_links(self):
        code, out, m = self.run_main(
            ["--from", "lts.20260501", "--to", "lts.20260505"],
            releases=[LTS_OLD, LTS_NEW])
        self.assertIsNone(code)
        self.assertIn("Simulated Diff", out)
        self.assertIn("Package Changes: lts.20260505", out)
        self.assertIn("bash", out)
        self.assertIn(
            "https://github.com/ublue-os/bluefin-lts/releases/tag/lts.20260505", out)
        m["download_sbom"].assert_not_called()
        m["generate_html"].assert_not_called()

    def test_lts_without_package_tables_says_no_changes(self):
        empty = dict(LTS_NEW, body="nothing here")
        code, out, _ = self.run_main(
            ["--from", "lts.20260501", "--to", "lts.20260505"], releases=[LTS_OLD, empty])
        self.assertIsNone(code)
        self.assertIn("No package changes in this release.", out)


class DakotaPathTests(MainHarness):
    ARGS = ["--from", "2026-05-01-aaaaaa", "--to", "2026-05-05-bbbbbb"]

    def test_sbom_diff_is_rendered(self):
        old = {"packages": [{"name": "curl", "versionInfo": "8.1", "sourceInfo": "tar"},
                            {"name": "gone", "versionInfo": "1.0", "sourceInfo": "tar"}]}
        new = {"packages": [{"name": "curl", "versionInfo": "8.2", "sourceInfo": "tar"},
                            {"name": "fresh", "versionInfo": "2.0", "sourceInfo": "tar"}]}
        code, out, m = self.run_main(
            self.ARGS, releases=[DAKOTA_OLD, DAKOTA_NEW], sboms=(old, new))
        self.assertIsNone(code)
        self.assertEqual(m["download_sbom"].call_count, 2)
        self.assertIn("Release Notes: 2026-05-05-bbbbbb", out)
        self.assertIn("1 package updated", out)
        self.assertIn("kernel", out)
        self.assertIn("Package Diff", out)
        self.assertIn("2026-05-01-aaaaaa", out)
        for pkg in ("curl", "gone", "fresh"):
            self.assertIn(pkg, out)

    def test_missing_sbom_reports_no_differences(self):
        code, out, _ = self.run_main(
            self.ARGS, releases=[DAKOTA_OLD, DAKOTA_NEW], sboms=(None, None))
        self.assertIsNone(code)
        self.assertIn("No package differences found between the two SBOMs.", out)

    def test_body_without_component_table(self):
        bare = dict(DAKOTA_NEW, body="just prose")
        code, out, _ = self.run_main(
            self.ARGS, releases=[DAKOTA_OLD, bare], sboms=(None, None))
        self.assertIsNone(code)
        self.assertIn("No component version table found.", out)


class LiveModeTests(MainHarness):
    DAKOTA_IMG = "ghcr.io/projectbluefin/dakota:latest"
    LTS_IMG = "ghcr.io/ublue-os/bluefin:lts"

    def test_no_staged_update_returns_early(self):
        code, out, m = self.run_main([], status=bootc_status(self.DAKOTA_IMG, staged=False))
        self.assertIsNone(code)
        self.assertIn("No staged update", out)
        m["fetch_releases"].assert_not_called()

    def test_unsupported_image_exits_1(self):
        code, out, m = self.run_main(
            [], status=bootc_status("ghcr.io/other/image:latest"))
        self.assertEqual(code, 1)
        self.assertIn("Unsupported image: ghcr.io/other/image:latest", out)
        m["fetch_releases"].assert_not_called()

    def test_no_release_near_staged_date_lists_recent_releases(self):
        code, out, _ = self.run_main(
            [], status=bootc_status(self.LTS_IMG, staged_ts="2026-09-09T00:00:00Z"),
            releases=[LTS_OLD])
        self.assertEqual(code, 1)
        self.assertIn("No GitHub release found near staged date 2026-09-09", out)
        self.assertIn("lts.20260501  (2026-05-01)", out)

    def test_lts_live_shows_header_with_dates_and_trimmed_digests(self):
        code, out, _ = self.run_main(
            [], status=bootc_status(self.LTS_IMG), releases=[LTS_OLD, LTS_NEW])
        self.assertIsNone(code)
        self.assertIn("2026-05-01", out)
        self.assertIn("2026-05-05", out)
        self.assertIn("a" * 20, out)
        self.assertNotIn("a" * 21, out)
        self.assertNotIn("sha256:", out)
        self.assertIn("Package Changes: lts.20260505", out)

    def test_dakota_predating_releases_uses_oldest_as_baseline(self):
        code, out, m = self.run_main(
            [], status=bootc_status(self.DAKOTA_IMG, booted_ts="2020-01-01T00:00:00Z"),
            releases=[DAKOTA_NEW, DAKOTA_OLD], sboms=(None, None))
        self.assertIsNone(code)
        self.assertIn("predates release automation", out)
        self.assertIn("first release: 2026-05-01-aaaaaa", out)
        self.assertEqual(m["download_sbom"].call_args_list[0].args[0], DAKOTA_OLD)


class HtmlOutputTests(MainHarness):
    LTS_ARGS = ["--from", "lts.20260501", "--to", "lts.20260505"]

    def test_html_flag_passes_path_and_reports_it(self):
        code, out, m = self.run_main(
            self.LTS_ARGS + ["--html", "report.html"], releases=[LTS_OLD, LTS_NEW])
        self.assertIsNone(code)
        args = m["generate_html"].call_args.args
        self.assertEqual(args[-1], "report.html")
        self.assertEqual(args[5], bc.VARIANTS["lts"])
        self.assertIsInstance(args[-2], dict)  # lts_sections for the LTS variant
        self.assertIn("HTML written to OUT.html", out)
        m["Popen"].assert_not_called()

    def test_dakota_html_gets_no_lts_sections(self):
        _, _, m = self.run_main(
            ["--from", "2026-05-01-aaaaaa", "--to", "2026-05-05-bbbbbb",
             "--html", "r.html"],
            releases=[DAKOTA_OLD, DAKOTA_NEW], sboms=(None, None))
        self.assertIsNone(m["generate_html"].call_args.args[-2])

    def test_open_uses_temp_file_and_xdg_open(self):
        _, out, m = self.run_main(
            self.LTS_ARGS + ["--open"], releases=[LTS_OLD, LTS_NEW])
        path = m["generate_html"].call_args.args[-1]
        self.addCleanup(lambda: os.path.exists(path) and os.unlink(path))
        self.assertTrue(path.startswith(tempfile.gettempdir()))
        self.assertIn("bluefin-changelog-", os.path.basename(path))
        self.assertTrue(path.endswith(".html"))
        m["Popen"].assert_called_once_with(["xdg-open", path])
        self.assertNotIn("HTML written to", out)

    def test_html_and_open_use_given_path_for_both(self):
        _, out, m = self.run_main(
            self.LTS_ARGS + ["--html", "r.html", "--open"], releases=[LTS_OLD, LTS_NEW])
        self.assertEqual(m["generate_html"].call_args.args[-1], "r.html")
        m["Popen"].assert_called_once_with(["xdg-open", "r.html"])
        self.assertIn("HTML written to", out)


if __name__ == "__main__":
    unittest.main()
