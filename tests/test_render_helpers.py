"""Tests for the HTML and Rich rendering helpers in bluefin-changelog.

Covers lts_diff_html, sbom_pkg_link, the _gh/_gl link builders (through
COMPONENT_LINKS) and the build_* Rich panel helpers.

Run with: python3 -m unittest discover -s tests -v
(needs the `rich` package the script imports; no network access).
"""

import importlib.machinery
import importlib.util
import io
import unittest
from pathlib import Path

from rich.console import Console

SCRIPT = Path(__file__).resolve().parent.parent / "bluefin-changelog"

loader = importlib.machinery.SourceFileLoader("bluefin_changelog", str(SCRIPT))
spec = importlib.util.spec_from_loader("bluefin_changelog", loader)
bc = importlib.util.module_from_spec(spec)
loader.exec_module(bc)


def render(renderable, width=120):
    """Render a Rich object to plain text."""
    buf = io.StringIO()
    Console(file=buf, width=width, color_system=None, force_terminal=False).print(
        renderable
    )
    return buf.getvalue()


class LinkBuilderTests(unittest.TestCase):
    def test_github_default_tag_has_v_prefix(self):
        links = bc.COMPONENT_LINKS["Podman"]
        self.assertEqual(
            links["release"]("5.0.1"),
            "https://github.com/containers/podman/releases/tag/v5.0.1",
        )
        self.assertEqual(
            links["compare"]("5.0.0", "5.0.1"),
            "https://github.com/containers/podman/compare/v5.0.0...v5.0.1",
        )

    def test_github_custom_tag_overrides_prefix(self):
        links = bc.COMPONENT_LINKS["fish"]
        self.assertEqual(
            links["release"]("4.0.0"),
            "https://github.com/fish-shell/fish-shell/releases/tag/4.0.0",
        )

    def test_gitlab_with_tag_function(self):
        links = bc.COMPONENT_LINKS["Mesa"]
        self.assertEqual(
            links["release"]("25.1.0"),
            "https://gitlab.freedesktop.org/mesa/mesa/-/releases/mesa-25.1.0",
        )
        self.assertEqual(
            links["compare"]("25.0.0", "25.1.0"),
            "https://gitlab.freedesktop.org/mesa/mesa/-/compare/mesa-25.0.0...mesa-25.1.0",
        )

    def test_gitlab_default_tag_is_bare_version(self):
        links = bc.COMPONENT_LINKS["pipewire"]
        self.assertEqual(
            links["release"]("1.4.0"),
            "https://gitlab.freedesktop.org/pipewire/pipewire/-/releases/1.4.0",
        )

    def test_builders_do_not_share_the_repo(self):
        self.assertNotEqual(
            bc.COMPONENT_LINKS["fzf"]["release"]("1"),
            bc.COMPONENT_LINKS["gum"]["release"]("1"),
        )

    def test_sudo_rs_links_to_commit_sha(self):
        links = bc.COMPONENT_LINKS["sudo-rs"]
        self.assertTrue(links["release"]("abc123").endswith("/commit/abc123"))
        self.assertTrue(links["compare"]("abc", "def").endswith("/compare/abc...def"))


class SbomPkgLinkTests(unittest.TestCase):
    def test_known_package(self):
        kind, repo, tag = bc.sbom_pkg_link("ghostty")
        self.assertEqual((kind, repo), ("release", "ghostty-org/ghostty"))
        self.assertEqual(tag("1.2"), "v1.2")

    def test_lookup_is_case_insensitive(self):
        self.assertEqual(bc.sbom_pkg_link("Podman")[1], "containers/podman")

    def test_bare_tag_packages(self):
        self.assertEqual(bc.sbom_pkg_link("fish")[2]("4.0"), "4.0")
        self.assertEqual(bc.sbom_pkg_link("flatpak")[2]("1.16"), "1.16")

    def test_unknown_package(self):
        self.assertIsNone(bc.sbom_pkg_link("not-a-package"))


class LtsDiffHtmlTests(unittest.TestCase):
    def test_empty_sections_render_placeholder(self):
        out = bc.lts_diff_html({})
        self.assertIn("No package changes in this release.", out)

    def test_sections_without_changes_are_skipped(self):
        out = bc.lts_diff_html({"Core": {"changed": {}, "added": {}, "removed": {}}})
        self.assertIn("No package changes in this release.", out)
        self.assertNotIn("Core Packages", out)

    def test_missing_keys_are_treated_as_empty(self):
        out = bc.lts_diff_html({"Core": {}})
        self.assertIn("No package changes in this release.", out)

    def test_renders_all_three_blocks_sorted(self):
        out = bc.lts_diff_html(
            {
                "Core": {
                    "changed": {"zlib": ("1", "2"), "bash": ("5.1", "5.2")},
                    "added": {"jq": "1.7"},
                    "removed": {"nano": "7.0"},
                }
            }
        )
        self.assertIn("Core Packages</h3>", out)
        self.assertIn('<span class="diff-count updated">2</span>', out)
        self.assertIn('<span class="diff-count added">1</span>', out)
        self.assertIn('<span class="diff-count removed">1</span>', out)
        self.assertIn('<td class="ver-old">5.1</td><td class="ver-new">5.2</td>', out)
        self.assertIn('<td class="ver-add">1.7</td>', out)
        self.assertIn('<td class="ver-rem">7.0</td>', out)
        self.assertLess(out.index("bash"), out.index("zlib"))
        self.assertNotIn("No package changes", out)

    def test_only_present_blocks_are_rendered(self):
        out = bc.lts_diff_html({"Core": {"added": {"jq": "1.7"}}})
        self.assertIn("diff-count added", out)
        self.assertNotIn("diff-count updated", out)
        self.assertNotIn("diff-count removed", out)

    def test_names_and_versions_are_escaped(self):
        out = bc.lts_diff_html(
            {"<Sec>": {"added": {"a<b>": "1&2"}, "changed": {"c": ("<o>", "<n>")}}}
        )
        self.assertIn("&lt;Sec&gt; Packages", out)
        self.assertIn("a&lt;b&gt;", out)
        self.assertIn("1&amp;2", out)
        self.assertIn("&lt;o&gt;", out)
        self.assertNotIn("<Sec>", out)
        self.assertNotIn("<b>", out)

    def test_multiple_sections_each_get_a_heading(self):
        out = bc.lts_diff_html(
            {
                "Core": {"added": {"a": "1"}},
                "Extra": {"removed": {"b": "2"}},
            }
        )
        self.assertIn("Core Packages</h3>", out)
        self.assertIn("Extra Packages</h3>", out)


class HeaderPanelTests(unittest.TestCase):
    def test_shows_dates_digests_and_label(self):
        text = render(
            bc.build_header_panel("2026-05-01", "2026-05-08", "aaaa1111", "bbbb2222")
        )
        self.assertIn("Bluefin", text)
        self.assertIn("Pending Update", text)
        self.assertIn("2026-05-01", text)
        self.assertIn("aaaa1111", text)
        self.assertIn("2026-05-08", text)
        self.assertIn("bbbb2222", text)

    def test_custom_label(self):
        text = render(bc.build_header_panel("a", "b", "c", "d", label="Bluefin LTS"))
        self.assertIn("Bluefin LTS", text)


class ComponentsTableTests(unittest.TestCase):
    def test_changed_component_shows_old_and_new(self):
        table = bc.build_components_table(
            {"Kernel": {"version": "6.12.1", "change": "`6.12.0` → `6.12.1`"}}
        )
        text = render(table)
        self.assertIn("Kernel", text)
        self.assertIn("6.12.0", text)
        self.assertIn("→", text)
        self.assertIn("6.12.1", text)
        self.assertNotIn("`", text)

    def test_unchanged_component_shows_dash(self):
        table = bc.build_components_table(
            {"GNOME": {"version": "48.1", "change": ""}}
        )
        text = render(table)
        self.assertIn("48.1", text)
        self.assertIn("—", text)
        self.assertNotIn("→", text)

    def test_row_per_component(self):
        table = bc.build_components_table(
            {
                "A": {"version": "1", "change": ""},
                "B": {"version": "2", "change": "1 → 2"},
            }
        )
        self.assertEqual(table.row_count, 2)

    def test_empty(self):
        self.assertEqual(bc.build_components_table({}).row_count, 0)


class DiffPanelsTests(unittest.TestCase):
    def test_no_input_no_panels(self):
        self.assertEqual(bc.build_diff_panels({}, {}, {}), [])

    def test_one_panel_per_nonempty_group(self):
        panels = bc.build_diff_panels({"a": ("1", "2")}, {"b": "1"}, {})
        self.assertEqual(len(panels), 2)
        self.assertIn("Updated (1)", render(panels[0]))
        self.assertIn("Added (1)", render(panels[1]))

    def test_all_three_groups_in_order(self):
        panels = bc.build_diff_panels({"a": ("1", "2")}, {"b": "1"}, {"c": "1"})
        titles = [render(p) for p in panels]
        self.assertIn("Updated", titles[0])
        self.assertIn("Added", titles[1])
        self.assertIn("Removed", titles[2])

    def test_changed_versions_longer_than_26_chars_are_truncated(self):
        long_old = "o" * 30
        long_new = "n" * 30
        text = render(bc.build_diff_panels({"pkg": (long_old, long_new)}, {}, {})[0])
        self.assertIn("o" * 24 + "…", text)
        self.assertIn("n" * 24 + "…", text)
        self.assertNotIn("o" * 25, text)

    def test_changed_version_of_exactly_26_chars_is_kept(self):
        ver = "v" * 26
        text = render(bc.build_diff_panels({"pkg": (ver, ver)}, {}, {})[0])
        self.assertIn(ver, text)
        self.assertNotIn("…", text)

    def test_changed_rows_are_sorted(self):
        text = render(
            bc.build_diff_panels({"zeta": ("1", "2"), "alpha": ("1", "2")}, {}, {})[0]
        )
        self.assertLess(text.index("alpha"), text.index("zeta"))

    def test_added_is_capped_at_40_with_overflow_row(self):
        added = {f"pkg{i:03d}": "1" for i in range(45)}
        panel = bc.build_diff_panels({}, added, {})[0]
        text = render(panel)
        self.assertIn("Added (45)", text)
        self.assertIn("pkg039", text)
        self.assertNotIn("pkg040", text)
        self.assertIn("and 5 more", text)

    def test_removed_is_capped_at_40_with_overflow_row(self):
        removed = {f"pkg{i:03d}": "1" for i in range(41)}
        text = render(bc.build_diff_panels({}, {}, removed)[0])
        self.assertIn("Removed (41)", text)
        self.assertNotIn("pkg040", text)
        self.assertIn("and 1 more", text)

    def test_exactly_40_has_no_overflow_row(self):
        added = {f"pkg{i:03d}": "1" for i in range(40)}
        text = render(bc.build_diff_panels({}, added, {})[0])
        self.assertIn("pkg039", text)
        self.assertNotIn("more", text)


class LtsPanelsTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(bc.build_lts_panels({}), [])

    def test_section_without_changes_is_skipped(self):
        self.assertEqual(bc.build_lts_panels({"Core": {}}), [])

    def test_one_outer_panel_per_section(self):
        panels = bc.build_lts_panels(
            {
                "Core": {"added": {"a": "1"}},
                "Extra": {"removed": {"b": "2"}},
                "Empty": {},
            }
        )
        self.assertEqual(len(panels), 2)
        self.assertIn("Core Packages", render(panels[0]))
        self.assertIn("Extra Packages", render(panels[1]))

    def test_inner_panels_show_counts_and_rows(self):
        panel = bc.build_lts_panels(
            {
                "Core": {
                    "changed": {"bash": ("5.1", "5.2")},
                    "added": {"jq": "1.7", "yq": "4"},
                    "removed": {"nano": "7.0"},
                }
            }
        )[0]
        text = render(panel)
        self.assertIn("Changed (1)", text)
        self.assertIn("Added (2)", text)
        self.assertIn("Removed (1)", text)
        for needle in ("bash", "5.1", "5.2", "jq", "1.7", "yq", "nano", "7.0"):
            self.assertIn(needle, text)

    def test_lts_does_not_truncate_long_versions_or_lists(self):
        long_ver = "x" * 30
        added = {f"pkg{i:03d}": long_ver for i in range(45)}
        text = render(bc.build_lts_panels({"Core": {"added": added}})[0], width=160)
        self.assertIn("Added (45)", text)
        self.assertIn("pkg044", text)
        self.assertIn(long_ver, text)
        self.assertNotIn("more", text)


if __name__ == "__main__":
    unittest.main()
