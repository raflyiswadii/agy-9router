"""Conversion helpers: Gemini generateContent <-> OpenAI chat completions.

The bridge uses 9router's OpenAI-compatible endpoint because 9router's Gemini
endpoint does not forward function declarations reliably. These helpers keep
the translation deterministic and testable without a network connection.
"""

from __future__ import annotations

import json
from typing import Any

FINISH_REASON = {
    "stop": "STOP",
    "length": "MAX_TOKENS",
    "tool_calls": "STOP",
    "function_call": "STOP",
    "content_filter": "SAFETY",
    "null": "STOP",
}

TYPE_MAP = {
    "OBJECT": "object",
    "ARRAY": "array",
    "STRING": "string",
    "NUMBER": "number",
    "INTEGER": "integer",
    "BOOLEAN": "boolean",
    "NULL": "null",
}


def _text_from_parts(parts: list[dict[str, Any]] | None) -> str:
    if not parts:
        return ""
    return "\n".join(str(p.get("text", "")) for p in parts if p.get("text"))


def normalize_schema(value: Any) -> Any:
    """Normalize Gemini-style JSON schema type names for OpenAI providers."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key == "type" and isinstance(item, str):
                out[key] = TYPE_MAP.get(item.upper(), item.lower())
            elif key in {"properties"} and isinstance(item, dict):
                out[key] = {k: normalize_schema(v) for k, v in item.items()}
            else:
                out[key] = normalize_schema(item)
        return out
    if isinstance(value, list):
        return [normalize_schema(v) for v in value]
    return value


def _openai_tools(body: dict[str, Any]) -> tuple[list[dict[str, Any]], Any]:
    tools: list[dict[str, Any]] = []
    for group in body.get("tools") or []:
        if not isinstance(group, dict):
            continue
        declarations = group.get("functionDeclarations") or group.get("function_declarations") or []
        for decl in declarations:
            if not isinstance(decl, dict) or not decl.get("name"):
                continue
            fn: dict[str, Any] = {"name": decl["name"]}
            if decl.get("description"):
                fn["description"] = decl["description"]
            params = (
                decl.get("parameters")
                or decl.get("parametersJsonSchema")
                or decl.get("parameters_json_schema")
            )
            if isinstance(params, dict) and params:
                fn["parameters"] = normalize_schema(params)
            tools.append({"type": "function", "function": fn})

    choice: Any = None
    config = (body.get("toolConfig") or {}).get("functionCallingConfig") or {}
    mode = str(config.get("mode", "")).upper()
    if tools:
        if mode == "NONE":
            choice = "none"
        elif mode == "ANY":
            allowed = config.get("allowedFunctionNames") or []
            if len(allowed) == 1:
                choice = {"type": "function", "function": {"name": allowed[0]}}
            else:
                choice = "required"
        else:
            choice = "auto"
    return tools, choice


def gemini_to_openai(body: dict[str, Any], model: str) -> dict[str, Any]:
    """Build an OpenAI chat-completions request from a Gemini request body."""
    messages: list[dict[str, Any]] = []

    system = body.get("systemInstruction") or body.get("system_instruction")
    if isinstance(system, dict):
        system_text = _text_from_parts(system.get("parts"))
        if system_text:
            messages.append({"role": "system", "content": system_text})

    pending: list[tuple[str, str]] = []
    call_counter = 0

    for turn in body.get("contents") or []:
        if not isinstance(turn, dict):
            continue
        role = str(turn.get("role", "user")).lower()
        parts = [p for p in (turn.get("parts") or []) if isinstance(p, dict)]

        # agy puts functionResponse parts in a role="model" turn. Extract them
        # before the role split so the model always receives the tool result.
        remaining: list[dict[str, Any]] = []
        for part in parts:
            fr = part.get("functionResponse") or part.get("function_response")
            if isinstance(fr, dict) and fr.get("name"):
                call_id = fr.get("id")
                if not call_id:
                    for idx, (name, cid) in enumerate(pending):
                        if name == fr["name"]:
                            call_id = cid
                            pending.pop(idx)
                            break
                if not call_id:
                    call_id = f"call_{fr['name']}"
                payload = fr.get("response")
                if isinstance(payload, dict) and set(payload.keys()) == {"output"}:
                    content = str(payload["output"])
                elif isinstance(payload, (dict, list)):
                    content = json.dumps(payload, ensure_ascii=False)
                else:
                    content = str(payload)
                messages.append(
                    {"role": "tool", "tool_call_id": call_id, "content": content}
                )
            elif "functionResponse" not in part and "function_response" not in part:
                remaining.append(part)

        if role in {"model", "assistant"}:
            text = ""
            tool_calls = []
            for part in remaining:
                if part.get("text"):
                    text += str(part["text"])
                fc = part.get("functionCall") or part.get("function_call")
                if isinstance(fc, dict) and fc.get("name"):
                    call_id = fc.get("id") or f"call_{call_counter}_{fc['name']}"
                    call_counter += 1
                    pending.append((fc["name"], call_id))
                    tool_calls.append(
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {
                                "name": fc["name"],
                                "arguments": json.dumps(fc.get("args") or {}, ensure_ascii=False),
                            },
                        }
                    )
            message: dict[str, Any] = {"role": "assistant"}
            if text:
                message["content"] = text
            if tool_calls:
                message["tool_calls"] = tool_calls
            if text or tool_calls:
                messages.append(message)
            continue

        text_parts: list[str] = []
        images: list[dict[str, Any]] = []
        for part in remaining:
            if part.get("text"):
                text_parts.append(str(part["text"]))
            inline = part.get("inlineData") or part.get("inline_data")
            if isinstance(inline, dict) and inline.get("data"):
                mime = inline.get("mimeType") or inline.get("mime_type") or "application/octet-stream"
                images.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{inline['data']}"},
                    }
                )
        if text_parts or images:
            if images:
                content: Any = []
                if text_parts:
                    content.append({"type": "text", "text": "\n".join(text_parts)})
                content.extend(images)
                messages.append({"role": "user", "content": content})
            else:
                messages.append({"role": "user", "content": "\n".join(text_parts)})

    request: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
    }

    generation = body.get("generationConfig") or {}
    if generation:
        mapping = {
            "temperature": "temperature",
            "topP": "top_p",
            "topK": "top_k",
            "maxOutputTokens": "max_tokens",
            "presencePenalty": "presence_penalty",
            "frequencyPenalty": "frequency_penalty",
            "seed": "seed",
            "stopSequences": "stop",
        }
        for src, dst in mapping.items():
            if src in generation and generation[src] is not None:
                request[dst] = generation[src]
        if str(generation.get("responseMimeType", "")).lower() == "application/json":
            request["response_format"] = {"type": "json_object"}

    tools, choice = _openai_tools(body)
    if tools:
        request["tools"] = tools
        if choice is not None:
            request["tool_choice"] = choice

    return request


ALIASES = {
    "path": ["Path", "FilePath", "File"],
    "filepath": ["Path", "FilePath", "File"],
    "file_path": ["Path", "FilePath", "File"],
    "file": ["Path", "File"],
    "filename": ["Path", "FilePath", "File"],
    "command": ["CommandLine"],
    "cmd": ["CommandLine"],
    "commandline": ["CommandLine"],
    "command_line": ["CommandLine"],
    "content": ["Content"],
    "text": ["Content"],
    "target": ["Target"],
    "old_string": ["Target"],
    "oldstring": ["Target"],
    "replacement": ["Replacement"],
    "new_string": ["Replacement"],
    "newstring": ["Replacement"],
    "query": ["Query"],
    "pattern": ["Pattern", "Query"],
    "url": ["Url", "URL"],
    "agent_name": ["TypeName"],
    "agentname": ["TypeName"],
    "typename": ["TypeName"],
    "type_name": ["TypeName"],
    "role": ["Role"],
    "prompt": ["Prompt"],
    "task": ["Prompt"],
    "model": ["Model"],
    "workspace": ["Workspace"],
    "summary": ["toolSummary"],
    "tool_summary": ["toolSummary"],
    "toolsummary": ["toolSummary"],
    "waitmsbeforeasync": ["WaitMsBeforeAsync"],
    "wait_ms_before_async": ["WaitMsBeforeAsync"],
}


def extract_schemas(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    schemas: dict[str, dict[str, Any]] = {}
    for group in body.get("tools") or []:
        if not isinstance(group, dict):
            continue
        declarations = group.get("functionDeclarations") or group.get("function_declarations") or []
        for decl in declarations:
            if isinstance(decl, dict) and decl.get("name"):
                schemas[decl["name"]] = (
                    decl.get("parameters")
                    or decl.get("parametersJsonSchema")
                    or decl.get("parameters_json_schema")
                    or {}
                )
    return schemas


def _candidate_keys(key: str) -> list[str]:
    raw = key.strip()
    compact = raw.replace("_", "").replace("-", "").lower()
    candidates = [raw, raw.lower(), compact]
    candidates.extend(ALIASES.get(raw, []))
    candidates.extend(ALIASES.get(raw.lower(), []))
    candidates.extend(ALIASES.get(compact, []))
    return candidates


def normalize_tool_args(
    tool_name: str, args: dict[str, Any], schema: dict[str, Any]
) -> dict[str, Any]:
    """Map model-generated argument names onto the exact schema agy expects."""
    props = schema.get("properties") or {}
    required = schema.get("required") or []
    if not isinstance(props, dict) or not props:
        return args

    by_compact = {str(k).replace("_", "").replace("-", "").lower(): k for k in props}
    by_lower = {str(k).lower(): k for k in props}

    mapped: dict[str, Any] = {}
    for key, value in (args or {}).items():
        target = None
        if key in props:
            target = key
        elif key.lower() in by_lower:
            target = by_lower[key.lower()]
        elif key.replace("_", "").replace("-", "").lower() in by_compact:
            target = by_compact[key.replace("_", "").replace("-", "").lower()]
        else:
            for candidate in _candidate_keys(key):
                if candidate in props:
                    target = candidate
                    break
                if candidate.lower() in by_lower:
                    target = by_lower[candidate.lower()]
                    break
        if target is not None and target not in mapped:
            mapped[target] = value

    # Common required fields that small models routinely omit.
    if "CommandLine" in props and "CommandLine" in mapped:
        if "toolSummary" in props and "toolSummary" not in mapped:
            cmd = str(mapped["CommandLine"]).strip().splitlines()[0]
            mapped["toolSummary"] = (cmd[:80] + "…") if len(cmd) > 80 else cmd
        if "WaitMsBeforeAsync" in props and "WaitMsBeforeAsync" not in mapped:
            mapped["WaitMsBeforeAsync"] = 5000

    if tool_name == "invoke_subagent":
        if "Role" in props and "Role" not in mapped and "TypeName" in mapped:
            mapped["Role"] = mapped["TypeName"]

    return {k: v for k, v in mapped.items() if k in props}


def normalize_gemini_tool_calls(
    response: dict[str, Any], schemas: dict[str, dict[str, Any]]
) -> None:
    for candidate in response.get("candidates") or []:
        content = candidate.get("content") or {}
        for part in content.get("parts") or []:
            call = part.get("functionCall")
            if isinstance(call, dict) and call.get("name") in schemas:
                call["args"] = normalize_tool_args(
                    call["name"], call.get("args") or {}, schemas[call["name"]]
                )


def openai_to_gemini(response: dict[str, Any], fallback_model: str) -> dict[str, Any]:
    """Convert a non-streaming OpenAI chat-completions response to Gemini."""
    choices = response.get("choices") or []
    if not choices:
        return {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": ""}]},
                    "finishReason": "STOP",
                    "index": 0,
                }
            ],
            "modelVersion": response.get("model", fallback_model),
        }

    choice = choices[0] or {}
    message = choice.get("message") or {}
    parts: list[dict[str, Any]] = []

    content = message.get("content")
    if isinstance(content, list):
        content = "\n".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    if content:
        parts.append({"text": str(content)})

    for tool_call in message.get("tool_calls") or []:
        if not isinstance(tool_call, dict):
            continue
        function = tool_call.get("function") or {}
        if not function.get("name"):
            continue
        try:
            args = json.loads(function.get("arguments") or "{}")
        except Exception:
            args = {}
        fc: dict[str, Any] = {"name": function["name"], "args": args}
        if tool_call.get("id"):
            fc["id"] = tool_call["id"]
        parts.append({"functionCall": fc})

    if not parts:
        parts.append({"text": ""})

    finish = str(choice.get("finish_reason") or "stop").lower()
    usage = response.get("usage") or {}
    usage_metadata: dict[str, Any] = {
        "promptTokenCount": int(usage.get("prompt_tokens") or 0),
        "candidatesTokenCount": int(usage.get("completion_tokens") or 0),
        "totalTokenCount": int(usage.get("total_tokens") or 0),
    }
    reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
    if reasoning:
        usage_metadata["thoughtsTokenCount"] = int(reasoning)

    return {
        "candidates": [
            {
                "content": {"role": "model", "parts": parts},
                "finishReason": FINISH_REASON.get(finish, "STOP"),
                "index": 0,
            }
        ],
        "usageMetadata": usage_metadata,
        "modelVersion": response.get("model", fallback_model),
    }


def gemini_error(message: str, status: int = 502) -> dict[str, Any]:
    return {
        "error": {
            "code": status,
            "message": message,
            "status": "INTERNAL" if status >= 500 else "INVALID_ARGUMENT",
        }
    }


def model_list(
    models: list[str], input_limit: int = 1_000_000, output_limit: int = 65_536
) -> dict[str, Any]:
    return {
        "models": [
            {
                "name": f"models/{name}",
                "displayName": name,
                "description": f"9router model alias for {name}",
                "supportedGenerationMethods": ["generateContent", "streamGenerateContent"],
                "inputTokenLimit": input_limit,
                "outputTokenLimit": output_limit,
            }
            for name in models
        ]
    }