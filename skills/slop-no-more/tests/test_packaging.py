"""Packaging tests: Agent Skills conformance, portable paths, and install.sh.

Run from the repo root:  python3 -m unittest discover -s slop-no-more/tests
"""
import os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
REPO = next((p for p in SKILL_DIR.parents if (p / "install.sh").is_file()), SKILL_DIR.parent)
SKILL_MD = SKILL_DIR / "SKILL.md"
INSTALL = REPO / "install.sh"
SPEC_FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return "", ""
    return m.group(1), text[m.end():]


class SpecTests(unittest.TestCase):
    def setUp(self):
        self.text = SKILL_MD.read_text(encoding="utf-8")
        self.fm, self.body = frontmatter(self.text)

    def test_name_matches_folder_and_spec(self):
        name = re.search(r"^name:\s*(.+)$", self.fm, re.M).group(1).strip()
        self.assertEqual(name, SKILL_DIR.name)
        self.assertRegex(name, r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertLessEqual(len(name), 64)

    def test_description_and_compatibility_limits(self):
        desc = re.search(r"^description:\s*(.+)$", self.fm, re.M).group(1).strip()
        self.assertTrue(desc)
        self.assertLessEqual(len(desc), 1024)
        compat = re.search(r"^compatibility:\s*(.+)$", self.fm, re.M).group(1).strip()
        self.assertLessEqual(len(compat), 500)

    def test_only_spec_fields(self):
        keys = set(re.findall(r"^([a-zA-Z][\w-]*):", self.fm, re.M))
        self.assertTrue(keys <= SPEC_FIELDS, f"non-spec fields: {keys - SPEC_FIELDS}")

    def test_body_under_500_lines(self):
        self.assertLess(len(self.body.splitlines()), 500)

    def test_referenced_files_exist(self):
        refs = set(re.findall(r"\b((?:references|scripts|prompts|data)/[A-Za-z0-9_.-]+)", self.text))
        missing = sorted(r for r in refs if not (SKILL_DIR / r).exists())
        self.assertEqual(missing, [], f"SKILL.md points at missing files: {missing}")


class PortablePathTests(unittest.TestCase):
    def setUp(self):
        self.text = SKILL_MD.read_text(encoding="utf-8")

    def test_skill_documents_portable_preferences(self):
        for needle in ("SLOP_NO_MORE_PREFS", "~/.config/slop-no-more/preferences.md",
                       "~/.claude/slop-no-more/preferences.md"):
            self.assertIn(needle, self.text)
        self.assertNotIn("Outside Claude Code", self.text)

    def test_preferences_template_documents_override(self):
        template = (SKILL_DIR / "preferences.md").read_text(encoding="utf-8")
        self.assertIn("SLOP_NO_MORE_PREFS", template)

    def test_scanner_pref_paths_include_xdg_and_env(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, SLOP_NO_MORE_PREFS=os.path.join(d, "mine.md"))
            code = ("import sys; sys.path.insert(0, %r); import slopscan as S; "
                    "print('\\n'.join(S.PREF_PATHS))" % str(SKILL_DIR / "scripts"))
            out = subprocess.check_output([sys.executable, "-c", code], env=env, text=True)
        paths = out.splitlines()
        self.assertTrue(paths[0].endswith("preferences.md"))
        self.assertTrue(any(p.endswith(os.path.join(".config", "slop-no-more", "preferences.md"))
                            for p in paths))
        self.assertTrue(paths[-1].endswith("mine.md"))


@unittest.skipUnless(os.name == "posix" and INSTALL.is_file(),
                     "install.sh is POSIX-only, and it is not shipped inside the skill zip")
class InstallerTests(unittest.TestCase):
    def run_install(self, *args, home):
        env = dict(os.environ, HOME=home)
        env.pop("SLOP_NO_MORE_PREFS", None)
        env.pop("DSH_HOME", None)
        return subprocess.run(["bash", str(INSTALL), *args], capture_output=True,
                              text=True, env=env, cwd=str(REPO))

    def test_dry_run_changes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_install("--dry-run", home=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("would install", r.stdout)
            self.assertFalse(os.path.exists(os.path.join(d, ".agents")))

    def test_symlink_install(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_install("--agent", "claude-code", home=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            dest = os.path.join(d, ".claude", "skills", "slop-no-more")
            self.assertTrue(os.path.islink(dest))
            self.assertEqual(os.path.realpath(dest), os.path.realpath(SKILL_DIR))

    def test_copy_install_skips_local_paper(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_install("--agent", "codex", "--copy", home=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            dest = Path(d, ".agents", "skills", "slop-no-more")
            self.assertTrue((dest / "SKILL.md").is_file())
            self.assertFalse((dest / "tests" / "local").exists())
            self.assertFalse((dest / "__pycache__").exists())

    def test_dsh_install(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_install("--agent", "dsh", home=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            dest = Path(d, ".dsh", "skills", "slop-no-more")
            self.assertTrue(dest.is_symlink())
            self.assertEqual(os.path.realpath(dest), os.path.realpath(SKILL_DIR))

    def test_unknown_agent_fails(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_install("--agent", "not-a-real-agent", home=d)
            self.assertEqual(r.returncode, 64)
            self.assertIn("unknown agent", r.stderr)

    def test_force_backs_up_outside_the_skills_tree(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d, ".claude", "skills", "slop-no-more")
            dest.mkdir(parents=True)
            (dest / "SKILL.md").write_text("old version\n", encoding="utf-8")
            r = self.run_install("--agent", "claude-code", "--force", home=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(os.path.islink(dest))
            backups = list(Path(d, ".local", "share", "slop-no-more", "backups")
                           .glob("slop-no-more-*"))
            self.assertEqual(len(backups), 1)
            self.assertTrue((backups[0] / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
