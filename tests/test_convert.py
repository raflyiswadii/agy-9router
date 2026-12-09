import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bridge.convert import (  # noqa: E402
    extract_schemas,
    gemini_to_openai,
    model_list,
    normalize_gemini_tool_calls,
    normalize_tool_args,
    openai_to_gemini,
)


class ToolArgumentTests(unittest.TestCase):
    def test_read_file_alias(self):
        schema = {
            "type": "object",
            "properties": {"Path": {"type": "string"}, "StartLine": {"type": "integer"}},
            "required": ["Path"],
        }
        args = normalize_tool_args("read_file", {"file_path": "/tmp/a"}, schema)
        self.assertEqual(args, {"Path": "/tmp/a"})
        args = normalize_tool_args("read_file", {"filename": "/tmp/b"}, schema)
        self.assertEqual(args, {"Path": "/tmp/b"})

    def test_run_command_required_defaults(self):
        schema = {
            "type": "object",
            "properties": {
                "CommandLine": {"type": "string"},
                "toolSummary": {"type": "string"},
                "WaitMsBeforeAsync": {"type": "integer"},
            },
            "required": ["CommandLine", "toolSummary", "WaitMsBeforeAsync"],
        }
        args = normalize_tool_args("run_command", {"command": "echo hi"}, schema)
        self.assertEqual(args["CommandLine"], "echo hi")
        self.assertEqual(args["toolSummary"], "echo hi")
        self.assertEqual(args["WaitMsBeforeAsync"], 5000)

    def test_invoke_subagent_alias(self):
        schema = {
            "type": "object",
            "properties": {
                "TypeName": {"type": "string"},
                "Role": {"type": "string"},
                "Prompt": {"type": "string"},
                "Model": {"type": "string"},
            },
            "required": ["TypeName", "Role", "Prompt"],
        }
        args = normalize_tool_args(
            "invoke_subagent", {"agent_name": "implementer", "prompt": "do it"}, schema
        )
        self.assertEqual(args["TypeName"], "implementer")
        self.assertEqual(args["Prompt"], "do it")
        self.assertEqual(args["Role"], "implementer")

    def test_parameters_json_schema_is_extracted(self):
        body = {
            "tools": [
                {
                    "functionDeclarations": [
                        {
                            "name": "read_file",
                            "parametersJsonSchema": {
                                "type": "object",
                                "properties": {"Path": {"type": "string"}},
                                "required": ["Path"],
                            },
                        }
                    ]
                }
            ]
        }
        schemas = extract_schemas(body)
        self.assertIn("read_file", schemas)
        self.assertIn("Path", schemas["read_file"]["properties"])

    def test_normalize_gemini_tool_calls(self):
        response = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"functionCall": {"name": "read_file", "args": {"file_path": "/x"}}}
                        ]
                    }
                }
            ]
        }
        schema = {
            "type": "object",
            "properties": {"Path": {"type": "string"}},
            "required": ["Path"],
        }
        normalize_gemini_tool_calls(response, {"read_file": schema})
        call = response["candidates"][0]["content"]["parts"][0]["functionCall"]
        self.assertEqual(call["args"], {"Path": "/x"})


class ConversionTests(unittest.TestCase):
    def test_gemini_request_contains_system_tools_and_history(self):
        body = {
            "systemInstruction": {"parts": [{"text": "be brief"}]},
            "contents": [
                {"role": "user", "parts": [{"text": "read"}]},
                {
                    "role": "model",
                    "parts": [
                        {
                            "functionCall": {
                                "name": "read_file",
                                "args": {"Path": "/x"},
                                "id": "call_1",
                            }
                        }
                    ],
                },
                {
                    "role": "model",
                    "parts": [
                        {
                            "functionResponse": {
                                "name": "read_file",
                                "id": "call_1",
                                "response": {"output": "hello"},
                            }
                        }
                    ],
                },
            ],
            "tools": [
                {
                    "functionDeclarations": [
                        {
                            "name": "read_file",
                            "parametersJsonSchema": {
                                "type": "object",
                                "properties": {"Path": {"type": "string"}},
                                "required": ["Path"],
                            },
                        }
                    ]
                }
            ],
        }
        request = gemini_to_openai(body, "fast-model")
        self.assertEqual(request["model"], "fast-model")
        self.assertFalse(request["stream"])
        self.assertEqual(request["messages"][0]["role"], "system")
        assistant = [m for m in request["messages"] if m["role"] == "assistant"][0]
        self.assertEqual(assistant["tool_calls"][0]["id"], "call_1")
        tool = [m for m in request["messages"] if m["role"] == "tool"][0]
        self.assertEqual(tool["tool_call_id"], "call_1")
        self.assertEqual(tool["content"], "hello")
        self.assertEqual(request["tools"][0]["function"]["name"], "read_file")

    def test_openai_tool_call_to_gemini(self):
        response = {
            "model": "qwen3.8-flash",
            "choices": [
                {
                    "message": {
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "read_file",
                                    "arguments": json.dumps({"Path": "/x"}),
                                },
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }
        converted = openai_to_gemini(response, "fast-model")
        part = converted["candidates"][0]["content"]["parts"][0]
        self.assertEqual(part["functionCall"]["name"], "read_file")
        self.assertEqual(part["functionCall"]["args"], {"Path": "/x"})
        self.assertEqual(part["functionCall"]["id"], "call_1")
        self.assertEqual(converted["candidates"][0]["finishReason"], "STOP")
        self.assertEqual(converted["usageMetadata"]["totalTokenCount"], 15)

    def test_openai_text_to_gemini(self):
        response = {
            "model": "deepseek",
            "choices": [
                {"message": {"content": "hello"}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        converted = openai_to_gemini(response, "strong-model")
        parts = converted["candidates"][0]["content"]["parts"]
        self.assertEqual(parts, [{"text": "hello"}])
        self.assertEqual(converted["candidates"][0]["finishReason"], "STOP")

    def test_model_list(self):
        listing = model_list(["agy9-fast", "agy9-strong"])
        names = [model["name"] for model in listing["models"]]
        self.assertEqual(names, ["models/agy9-fast", "models/agy9-strong"])
        self.assertEqual(listing["models"][0]["inputTokenLimit"], 1_000_000)


if __name__ == "__main__":
    unittest.main()