"""Tests for generate_html and the SBOM download/fetch helpers in bluefin-changelog.

generate_html assembles the whole pending-update page: header, optional
component chips, and either the LTS package tables or the SBOM diff tables
with upstream compare/release links. download_sbom and fetch_releases feed it.
Network access is stubbed and the on-disk cache is redirected to a temp dir.

Run with: python3 -m unittest discover -s tests -v
(needs the `rich` package the script imports; no network access).
"""

import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "bluefin-changelog"

loader = importlib.machinery.SourceFileLoader("bluefin_changelog", str(SCRIPT))
spec = importlib.util.spec_from_loader("bluefin_changelog", loader)
bc = importlib.util.module_from_spec(spec)
loader.exec_module(bc)


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class GenerateHtmlTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = os.path.join(tmp.name, "report.html")
        self.cfg = bc.VARIANTS["dakota"]
        self.release = {"tag_name": "20260101"}

    def build(self, **overrides):
        kwargs = dict(
            booted_date="2025-12-01",
            staged_date="2026-01-01",
            booted_digest="aaaa1111",
            staged_digest="bbbb2222",
            staged_release=self.release,
            variant_cfg=self.cfg,
            key_components=None,
            changed={},
            added={},
            removed={},
            sbom_note=False,
            from_tag="old",
            to_tag="new",
            lts_sections=None,
            output_path=self.out,
        )
        kwargs.update(overrides)
        path = bc.generate_html(**kwargs)
        self.assertEqual(path, self.out)
        return Path(self.out).read_text()

    def test_returns_output_path_and_writes_a_complete_document(self):
        page = self.build()
        self.assertTrue(page.startswith("<!DOCTYPE html>"))
        self.assertTrue(page.rstrip().endswith("</html>"))

    def test_header_carries_variant_label_dates_digests_and_release_link(self):
        page = self.build()
        self.assertIn("<title>Bluefin Dakota — Pending Update 20260101</title>", page)
        self.assertIn('<h1 class="page-title">Bluefin Dakota</h1>', page)
        self.assertIn("Pending update — January 1, 2026", page)
        self.assertIn('<span class="date">2025-12-01</span>', page)
        self.assertIn('<span class="date">2026-01-01</span>', page)
        self.assertIn('<span class="tag">aaaa1111…</span>', page)
        self.assertIn('<span class="tag">bbbb2222…</span>', page)
        self.assertIn(
            'href="https://github.com/projectbluefin/dakota/releases/tag/20260101"',
            page,
        )
        self.assertIn(f'src="{self.cfg["image_img"]}"', page)

    def test_lts_variant_uses_its_own_repo_and_label(self):
        page = self.build(variant_cfg=bc.VARIANTS["lts"])
        self.assertIn("Bluefin LTS — Pending Update 20260101", page)
        self.assertIn(
            "https://github.com/ublue-os/bluefin-lts/releases/tag/20260101", page
        )

    def test_unparseable_staged_date_is_shown_verbatim(self):
        page = self.build(staged_date="not-a-date")
        self.assertIn("Pending update — not-a-date", page)

    def test_footer_links_to_docs_and_release(self):
        page = self.build()
        self.assertIn('href="https://docs.projectbluefin.io/changelogs"', page)
        self.assertIn("View on GitHub →", page)

    def test_dynamic_values_are_html_escaped(self):
        cfg = dict(self.cfg, label="<b>Evil</b>")
        page = self.build(
            variant_cfg=cfg,
            staged_release={"tag_name": '"><script>x</script>'},
            booted_digest="<i>d</i>",
            changed={"<img src=x>": ("1<", "2>")},
            added={"pk&g": "v\"1"},
            removed={"<rm>": "9"},
        )
        self.assertNotIn("<script>x</script>", page)
        self.assertNotIn("<b>Evil</b>", page)
        self.assertNotIn("<i>d</i>", page)
        self.assertNotIn("<img src=x>", page)
        self.assertNotIn("<rm>", page)
        self.assertIn("&lt;b&gt;Evil&lt;/b&gt;", page)
        self.assertIn("pk&amp;g", page)
        self.assertIn("1&lt;", page)

    def test_no_component_section_without_key_components(self):
        page = self.build(key_components=None)
        self.assertNotIn("Component Versions", page)
        page = self.build(key_components={})
        self.assertNotIn("Component Versions", page)

    def test_key_components_render_chips_and_mark_changes(self):
        page = self.build(
            key_components={
                "Podman": {"version": "5.0.1", "change": "5.0.0 → 5.0.1"},
                "fish": {"version": "4.0.0", "change": "unchanged"},
            }
        )
        self.assertIn("Component Versions", page)
        # Changed component: compare link and old version shown.
        self.assertIn(
            "https://github.com/containers/podman/compare/v5.0.0...v5.0.1", page
        )
        self.assertIn('<span class="chipOld_vZzQ">5.0.0</span>', page)
        # Unchanged component (no arrow in change): plain release link, no old version.
        self.assertIn(
            "https://github.com/fish-shell/fish-shell/releases/tag/4.0.0", page
        )
        body = page.split("</style>", 1)[1]
        self.assertEqual(body.count('class="versionChip_TGoY chipChanged_q9Uf"'), 1)
        self.assertEqual(body.count('class="versionChip_TGoY"'), 1)

    def test_change_text_is_stripped_of_backticks_before_use_as_old_version(self):
        page = self.build(
            key_components={
                "Podman": {"version": "5.0.1", "change": "`5.0.0` → `5.0.1`"}
            }
        )
        self.assertIn('<span class="chipOld_vZzQ">5.0.0</span>', page)

    def test_sbom_mode_heading_and_empty_message(self):
        page = self.build()
        self.assertIn("Package Diff (SBOM)", page)
        self.assertIn("No package differences found between the two SBOMs.", page)
        self.assertNotIn('class="diff-block"', page)
        self.assertNotIn("sbom-note", page.split("</style>", 1)[1])

    def test_sbom_note_banner_names_the_baseline_tags(self):
        page = self.build(sbom_note=True, from_tag="20250101", to_tag="20250202")
        body = page.split("</style>", 1)[1]
        self.assertIn("SBOM baseline note:", body)
        self.assertIn("(2025-12-01)", body)
        self.assertIn("<code>20250101</code> → <code>20250202</code>", body)

    def test_sbom_diff_rows_are_sorted_and_counted(self):
        page = self.build(
            changed={"zlib": ("1", "2"), "alpha": ("3", "4")},
            added={"new-pkg": "1.0"},
            removed={"old-pkg": "0.9"},
        )
        self.assertLess(page.index(">alpha<"), page.index(">zlib<"))
        self.assertIn('<span class="diff-count updated">2</span>', page)
        self.assertIn('<span class="diff-count added">1</span>', page)
        self.assertIn('<span class="diff-count removed">1</span>', page)
        self.assertNotIn("No package differences", page)

    def test_sbom_rows_link_known_packages_only(self):
        page = self.build(
            changed={"podman": ("5.0.0", "5.0.1"), "mystery": ("1", "2")},
            added={"fish": "4.0.0", "mystery2": "1"},
        )
        self.assertIn(
            'href="https://github.com/containers/podman/compare/v5.0.0...v5.0.1"',
            page,
        )
        self.assertIn(">diff ↗</a>", page)
        self.assertEqual(page.count(">diff ↗</a>"), 1)
        self.assertIn(
            'href="https://github.com/fish-shell/fish-shell/releases/tag/4.0.0"',
            page,
        )
        self.assertEqual(page.count(">release ↗</a>"), 1)
        # Unknown packages still get a row, with an empty link cell.
        self.assertIn('<td class="pkg-name">mystery</td>', page)
        self.assertIn('<td class="diff-link"></td></tr>', page)

    def test_only_removed_packages_still_renders_a_table(self):
        page = self.build(removed={"gone": "1.2.3"})
        self.assertIn("Removed", page)
        self.assertIn('<td class="ver-rem">1.2.3</td>', page)
        self.assertNotIn("No package differences", page)
        self.assertNotIn('class="diff-count updated"', page)

    def test_lts_sections_replace_the_sbom_diff(self):
        page = self.build(
            variant_cfg=bc.VARIANTS["lts"],
            lts_sections={
                "Core": {
                    "changed": {"kernel": ("6.1", "6.2")},
                    "added": {},
                    "removed": {},
                }
            },
            # Ignored in LTS mode:
            changed={"sbom-only": ("1", "2")},
            sbom_note=True,
        )
        self.assertIn("Package Changes", page)
        self.assertNotIn("Package Diff (SBOM)", page)
        self.assertIn("Core Packages", page)
        self.assertIn('<td class="pkg-name">kernel</td>', page)
        self.assertNotIn("sbom-only", page)
        self.assertNotIn("SBOM baseline note", page.split("</style>", 1)[1])

    def test_empty_lts_sections_say_no_changes(self):
        page = self.build(lts_sections={})
        self.assertIn("No package changes in this release.", page)


class DownloadSbomTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(bc, "CACHE_DIR", tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.release = {"tag_name": "t1", "assets_url": "https://api/assets"}

    def test_downloads_the_spdx_asset_and_caches_it(self):
        assets = [
            {"name": "notes.txt", "browser_download_url": "https://dl/notes"},
            {"name": "img.spdx.json", "browser_download_url": "https://dl/sbom"},
        ]
        sbom = {"packages": [{"name": "fish"}]}

        def fake_urlopen(req, timeout=None):
            self.assertEqual(req.full_url, "https://dl/sbom")
            self.assertEqual(req.get_header("User-agent"), "bluefin-changelog/1.0")
            return _FakeResponse(sbom)

        with mock.patch.object(bc, "fetch_json", return_value=assets) as fj, \
                mock.patch.object(bc.urllib.request, "urlopen",
                                  side_effect=fake_urlopen) as uo:
            self.assertEqual(bc.download_sbom(self.release), sbom)
            fj.assert_called_once_with("https://api/assets",
                                       cache_key="assets_t1", max_age_s=86400)
            self.assertEqual(uo.call_count, 1)

        # Second call is served from the cache without touching the network.
        with mock.patch.object(bc, "fetch_json") as fj, \
                mock.patch.object(bc.urllib.request, "urlopen") as uo:
            self.assertEqual(bc.download_sbom(self.release), sbom)
            fj.assert_not_called()
            uo.assert_not_called()

    def test_returns_none_when_no_spdx_asset_exists(self):
        assets = [{"name": "notes.txt", "browser_download_url": "https://dl/n"}]
        with mock.patch.object(bc, "fetch_json", return_value=assets), \
                mock.patch.object(bc.urllib.request, "urlopen") as uo:
            self.assertIsNone(bc.download_sbom(self.release))
            uo.assert_not_called()


class FetchJsonCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(bc, "CACHE_DIR", tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_fetch_releases_requests_the_variant_repo_and_caches(self):
        cfg = {"repo": "ublue-os/bluefin-lts"}
        seen = []

        def fake_urlopen(req, timeout=None):
            seen.append(req.full_url)
            return _FakeResponse([{"tag_name": "r1"}])

        with mock.patch.object(bc.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            first = bc.fetch_releases(cfg)
            second = bc.fetch_releases(cfg)
        self.assertEqual(first, [{"tag_name": "r1"}])
        self.assertEqual(second, first)
        self.assertEqual(
            seen,
            [f"{bc.API_BASE}/ublue-os/bluefin-lts/releases?per_page=30"],
        )
        self.assertTrue(
            os.path.exists(os.path.join(bc.CACHE_DIR,
                                        "releases_ublue-os_bluefin-lts.json"))
        )

    def test_fetch_json_without_cache_key_never_writes_the_cache(self):
        with mock.patch.object(bc.urllib.request, "urlopen",
                               return_value=_FakeResponse({"a": 1})):
            self.assertEqual(bc.fetch_json("https://x"), {"a": 1})
        self.assertEqual(os.listdir(bc.CACHE_DIR), [])


if __name__ == "__main__":
    unittest.main()
