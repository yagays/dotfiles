"""Render the repository against a temporary home without running installers."""

import json
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("chezmoi"), "chezmoi is not installed")
class ChezmoiTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.home = base / "home"
        self.home.mkdir()
        config = base / "chezmoi.toml"
        config.touch()
        self.command = [
            "chezmoi", "--source", ROOT, "--destination", self.home,
            "--config", config, "--persistent-state", base / "state",
        ]

    def render(self, system="darwin"):
        data = {"chezmoi": {"homeDir": str(self.home), "hostname": "test-host", "os": system}}
        return json.loads(subprocess.check_output([
            *self.command, "--override-data", json.dumps(data), "dump", "--format=json",
        ]))

    def test_managed_paths_and_os_specific_settings(self):
        for system in ("darwin", "linux"):
            with self.subTest(system=system):
                files = self.render(system)
                for path in ("README.md", "docs", "tests", ".zshrc.local", ".config/agy.env"):
                    self.assertNotIn(path, files)
                self.assertEqual(".config/karabiner/scripts/cmux-toggle.sh" in files, system == "darwin")
                self.assertEqual("osxkeychain" in files[".gitconfig"]["contents"], system == "darwin")

    def test_zsh_load_order_and_local_overrides(self):
        lines = self.render()[".zshrc"]["contents"].splitlines()
        modules = (
            "exports", "directory", "history", "prompt", "misc", "abbreviation",
            "zinit", "completions", "aliases", "functions", "claude", "mise",
        )
        paths = [f"$HOME/.zsh/{name}.zsh" for name in modules] + ["$HOME/.zshrc.local"]
        self.assertEqual(
            [line for line in lines if line and not line.startswith("#")],
            [f'[ -f "{path}" ] && source "{path}"' for path in paths],
        )

    def test_telemetry_matches_initial_claude_settings(self):
        files = self.render()
        env = json.loads(files[".claude/settings.json"]["contents"])["env"]
        exports = {}
        for line in files[".zsh/claude.zsh"]["contents"].splitlines():
            words = shlex.split(line, comments=True)
            if words:
                self.assertEqual(words[0], "export")
                key, value = words[1].split("=", 1)
                exports[key] = value
        self.assertEqual(exports, env)
        self.assertEqual(exports["OTEL_RESOURCE_ATTRIBUTES"], "host.name=test-host")

    def test_local_settings_survive_and_hooks_are_added_only_once(self):
        paths = (".claude/settings.json", ".codex/hooks.json")
        existing = {"hooks": [{"type": "command", "command": "local-command"}]}
        config = {"other": True, "hooks": {"SessionStart": [existing]}}
        for path in paths:
            (self.home / path).parent.mkdir()
            (self.home / path).write_text(json.dumps(config))
        first = self.render()
        for path in paths:
            contents = first[path]["contents"]
            settings = json.loads(contents)
            hooks = settings.pop("hooks")
            self.assertEqual(settings, {"other": True})
            self.assertEqual(hooks["SessionStart"][0], existing)
            self.assertEqual(len(hooks["SessionStart"]), 2)
            self.assertTrue(hooks["UserPromptSubmit"][0]["hooks"][0]["async"])
            self.assertEqual(hooks["SessionEnd"][0]["hooks"][0]["timeout"], 3)
            (self.home / path).write_text(contents)
        second = self.render()
        for path in paths:
            self.assertEqual(first[path], second[path])

    def test_agy_uses_named_flat_handlers_and_preserves_local_hooks(self):
        path = ".gemini/config/hooks.json"
        target = self.home / path
        target.parent.mkdir(parents=True)
        existing = {"command": "local-command"}
        local = {"Stop": [existing]}
        target.write_text(json.dumps({
            "local-hook": local,
            "herdr-summary": {"enabled": False, "SessionStart": [existing]},
        }))
        first = self.render()[path]["contents"]
        hooks = json.loads(first)
        self.assertEqual(hooks["local-hook"], local)
        handler = {
            "type": "command", "timeout": 5,
            "command": f'python3 "{self.home}/.config/herdr/hooks/summary.py" agy',
        }
        self.assertEqual(hooks["herdr-summary"], {
            "enabled": False, "SessionStart": [existing, handler], "PreInvocation": [handler],
        })
        target.write_text(first)
        self.assertEqual(self.render("linux")[path]["contents"], first)
