"""Offline regression tests for Cowork packaging and change selection."""

import copy
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import zipfile
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("packaging", Path(__file__).with_name("package-plugins.py"))
packaging = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packaging)


class PackagingTests(unittest.TestCase):
    def setUp(self):
        self.config = packaging.validate_config(json.loads(
            (packaging.ROOT / packaging.CONFIG).read_text(encoding="utf-8")
        ))

    def test_archives_preserve_every_skill_file_and_manifest_targets(self):
        with tempfile.TemporaryDirectory() as output:
            for entry in self.config["plugins"]:
                with self.subTest(plugin=entry["name"]):
                    target = packaging.build_plugin(
                        packaging.ROOT, self.config, entry["name"], Path(output)
                    )
                    with zipfile.ZipFile(target) as archive:
                        self.assertIsNone(archive.testzip())
                        manifest = json.loads(archive.read("manifest.json"))
                        self.assertEqual(manifest["id"], entry["id"])
                        self.assertEqual(manifest["manifestVersion"], "1.28")
                        self.assertEqual(manifest["developer"], self.config["developer"])
                        self.assertNotIn("plugin.json", archive.namelist())
                        expected = {"manifest.json", "color.png", "outline.png"}
                        source = packaging.ROOT / "agent-packs" / entry["name"]
                        for skill in manifest["agentSkills"]:
                            relative = skill["folder"].removeprefix("./")
                            self.assertIn(f"{relative}/SKILL.md", archive.namelist())
                            for file in (source / relative).rglob("*"):
                                if file.is_file():
                                    name = file.relative_to(source).as_posix()
                                    expected.add(name)
                                    self.assertEqual(archive.read(name), file.read_bytes())
                        self.assertEqual(set(archive.namelist()), expected)
                        for icon, size in (("color.png", 192), ("outline.png", 32)):
                            data = archive.read(icon)
                            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                            self.assertEqual(struct.unpack(">II", data[16:24]), (size, size))

    def test_rejects_unselected_plugins_and_duplicate_identity(self):
        with self.assertRaisesRegex(ValueError, "not opted in"):
            packaging.build_plugin(packaging.ROOT, self.config, "spec-author", Path("."))
        invalid = copy.deepcopy(self.config)
        invalid["plugins"][1]["id"] = invalid["plugins"][0]["id"]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            packaging.validate_config(invalid)

    def test_companion_limits_and_unsafe_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            skill = Path(temp) / "example"
            skill.mkdir()
            (skill / "SKILL.md").write_text(
                '---\nname: example\ndescription: "Example skill"\n---\n# Example\n'
            )
            unsafe = skill / ".secret"
            unsafe.write_text("no")
            with self.assertRaisesRegex(ValueError, "Unsafe companion"):
                packaging.skill_files(skill)
            unsafe.unlink()
            for index in range(21):
                (skill / f"ref-{index}.md").write_text("reference")
            with self.assertRaisesRegex(ValueError, "limits exceeded"):
                packaging.skill_files(skill)

    def test_changed_pack_only_and_unrelated_changes(self):
        with patch.object(packaging, "git", return_value=(
            b"agent-packs/spec-writer/skills/spec-writer/SKILL.md\0"
            b"agent-packs/spec-author/README.md\0"
        )):
            self.assertEqual(packaging.selected_plugins(Path("."), self.config, "base", "head"),
                             ["spec-writer"])
        with patch.object(packaging, "git", return_value=b"README.md\0"):
            self.assertEqual(packaging.selected_plugins(Path("."), self.config, "base", "head"), [])
        with patch.object(packaging, "git", return_value=b"scripts/package-plugins.py\0"):
            self.assertEqual(packaging.selected_plugins(Path("."), self.config, "base", "head"),
                             ["spec-writer", "brief-writer"])
        for base in ("", "0" * 40, None):
            self.assertEqual(packaging.selected_plugins(Path("."), self.config, base, "head"),
                             ["spec-writer", "brief-writer"])

    def test_config_changes_build_only_affected_entries(self):
        old = copy.deepcopy(self.config)
        old["plugins"] = old["plugins"][:1]
        with patch.object(packaging, "git", side_effect=[
            b"plugin-builds.json\0", b"plugin-builds.json\n", json.dumps(old).encode()
        ]):
            self.assertEqual(packaging.selected_plugins(Path("."), self.config, "base", "head"),
                             ["brief-writer"])
        old = copy.deepcopy(self.config)
        old["developer"]["name"] = "Old publisher"
        with patch.object(packaging, "git", side_effect=[
            b"plugin-builds.json\0", b"plugin-builds.json\n", json.dumps(old).encode()
        ]):
            self.assertEqual(packaging.selected_plugins(Path("."), self.config, "base", "head"),
                             ["spec-writer", "brief-writer"])
        with patch.object(packaging, "git", side_effect=[b"plugin-builds.json\0", b""]):
            self.assertEqual(packaging.selected_plugins(Path("."), self.config, "base", "head"),
                             ["spec-writer", "brief-writer"])
        old = copy.deepcopy(self.config)
        old["plugins"].append({"name": "retired-plugin"})
        with patch.object(packaging, "git", side_effect=[
            b"plugin-builds.json\0", b"plugin-builds.json\n", json.dumps(old).encode()
        ]):
            self.assertEqual(packaging.selected_plugins(Path("."), self.config, "base", "head"), [])
        old = copy.deepcopy(self.config)
        old["plugins"][0]["shortDescription"] = "Previous description"
        with patch.object(packaging, "git", side_effect=[
            b"plugin-builds.json\0", b"plugin-builds.json\n", json.dumps(old).encode()
        ]):
            self.assertEqual(packaging.selected_plugins(Path("."), self.config, "base", "head"),
                             ["spec-writer"])

    def test_real_git_diff_handles_whole_push_and_deleted_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root).decode().strip()

            git("init", "--quiet")
            git("config", "user.name", "Packaging tests")
            git("config", "user.email", "tests@example.invalid")
            pack = root / "agent-packs" / "spec-writer"
            pack.mkdir(parents=True)
            source = pack / "old.md"
            source.write_text("original")
            git("add", "--", ".")
            git("commit", "--quiet", "-m", "Initial test fixture")
            base = git("rev-parse", "HEAD")
            source.unlink()
            git("add", "--", ".")
            git("commit", "--quiet", "-m", "Delete pack file")
            (root / "unrelated.md").write_text("unrelated")
            git("add", "--", ".")
            git("commit", "--quiet", "-m", "Unrelated last commit")
            self.assertEqual(packaging.selected_plugins(root, self.config, base, "HEAD"),
                             ["spec-writer"])


if __name__ == "__main__":
    unittest.main()
