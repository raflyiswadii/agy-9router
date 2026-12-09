import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bridge.roles_mcp import TOOL_ROLES, TOOLS  # noqa: E402


class RolesMcpTests(unittest.TestCase):
    def test_tool_names(self):
        names = [tool["name"] for tool in TOOLS]
        self.assertEqual(names, ["agy9_implementer", "agy9_reviewer"])
        self.assertEqual(TOOL_ROLES["agy9_implementer"], "implementer")
        self.assertEqual(TOOL_ROLES["agy9_reviewer"], "reviewer")

    def test_task_is_required(self):
        for tool in TOOLS:
            schema = tool["inputSchema"]
            self.assertIn("task", schema["required"])
            self.assertEqual(schema["properties"]["task"]["type"], "string")


if __name__ == "__main__":
    unittest.main()