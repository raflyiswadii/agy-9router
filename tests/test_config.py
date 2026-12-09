import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bridge.config import ConfigError, load_config, resolve_model  # noqa: E402


def write_config(models=None):
    payload = {
        "models": models or {"fast": "my-fast", "strong": "my-strong"},
        "aliases": {"agy9-fast": "fast", "agy9-strong": "strong"},
        "tier_map": {"gemini-3.8-flash": "fast", "gemini-4-argon": "strong"},
    }
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump(payload, handle)
    handle.close()
    return handle.name


class ConfigTests(unittest.TestCase):
    def tearDown(self):
        for key in ("AGY9_FAST_MODEL", "AGY9_STRONG_MODEL"):
            os.environ.pop(key, None)

    def test_missing_models_raises(self):
        path = write_config({"fast": "", "strong": ""})
        try:
            with self.assertRaises(ConfigError):
                load_config(path)
        finally:
            os.unlink(path)

    def test_env_overrides_file(self):
        path = write_config({"fast": "file-fast", "strong": "file-strong"})
        try:
            with mock.patch.dict(
                os.environ, {"AGY9_FAST_MODEL": "env-fast", "AGY9_STRONG_MODEL": "env-strong"}
            ):
                config = load_config(path)
            self.assertEqual(config["models"]["fast"], "env-fast")
            self.assertEqual(config["models"]["strong"], "env-strong")
        finally:
            os.unlink(path)

    def test_resolve_alias_and_tier(self):
        path = write_config()
        try:
            config = load_config(path)
        finally:
            os.unlink(path)
        self.assertEqual(resolve_model("agy9-fast", config), "my-fast")
        self.assertEqual(resolve_model("agy9-strong", config), "my-strong")
        self.assertEqual(resolve_model("gemini-3.8-flash", config), "my-fast")
        self.assertEqual(resolve_model("gemini-4-argon", config), "my-strong")

    def test_resolve_fallbacks_and_direct_model(self):
        config = {
            "models": {"fast": "fast-model", "strong": "strong-model"},
            "aliases": {},
            "tier_map": {},
        }
        self.assertEqual(resolve_model("gemini-3.8-flash-high", config), "fast-model")
        self.assertEqual(resolve_model("gemini-pro-latest", config), "strong-model")
        self.assertEqual(resolve_model("gemini-4-carbon", config), "gemini-4-carbon")
        self.assertEqual(resolve_model("gemini-4-neon", config), "gemini-4-neon")
        self.assertEqual(resolve_model("openai/gpt-x", config), "openai/gpt-x")


if __name__ == "__main__":
    unittest.main()