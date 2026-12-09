# Research notes

## Question

Can Antigravity CLI subagents run on 9router models chosen by the user?

Short answer: **yes**, with a local Gemini-to-OpenAI bridge. `agy` itself only accepts model
tiers for subagents, so the bridge maps the tier-resolved Gemini IDs to two user-configured
roles: `fast` and `strong`.

The test machine happened to use 9router combo aliases named `haiku` and `sonnet`, but those
names are local. They are examples, not assumptions in the code.

## Constraints found in agy

- Custom agent frontmatter accepts only `model: inherit | flash | pro`. Exact model IDs are not
  supported for subagents. See the Antigravity subagent docs and issues #1270 / #2048.
- `invoke_subagent` also accepts a `Model` argument, but its schema is the same tier enum
  (`inherit`, `flash_lite`, `flash`, `pro`). See issue #1195 and feature request #1237.
- `agy` can use a custom Gemini-compatible endpoint through `settings.json`:
  - `modelProvider: "gemini"`
  - `GEMINI_API_KEY`
  - `GOOGLE_GEMINI_BASE_URL`
  - `customModelsConfig.customModels.<key>.modelName = "gemini-api://<model>"`
  This works for the **session** model. Verified.
- The CLI sends `parametersJsonSchema` for tool declarations, not `parameters`.
- The CLI sends `functionResponse` parts inside a `role: "model"` turn.
- `agy` resolves subagent tiers to Gemini model IDs on the current build:
  - `flash` -> `gemini-3.8-flash` (sometimes `gemini-flash-latest`)
  - `pro` -> `gemini-4-argon`

## 9router endpoint tests

### Gemini endpoint

```bash
curl -X POST "$NINEROUTER_BASE_URL/v1beta/models/haiku:generateContent" \
  -H "Authorization: Bearer $NINEROUTER_API_KEY" \
  -d '{"contents":[{"role":"user","parts":[{"text":"Call get_time"}]}],
       "tools":[{"functionDeclarations":[{"name":"get_time", ...}]}]}'
```

The model replied that no such tool was available. The Gemini endpoint did not forward the
function declarations to the upstream model.

### OpenAI endpoint

```bash
curl -X POST "$NINEROUTER_BASE_URL/v1/chat/completions" \
  -H "Authorization: Bearer $NINEROUTER_API_KEY" \
  -d '{"model":"haiku","messages":[...],
       "tools":[{"type":"function","function":{"name":"get_time", ...}}]}'
```

Response for `haiku` (qwen3.8-flash) and `sonnet` (deepseek-v4.1-flash-1017) contained proper
`tool_calls` with `finish_reason: "tool_calls"`. This is why the bridge targets
`/v1/chat/completions`.

## Bridge decisions

1. **Translate, don't patch.** A local HTTP server is less invasive than modifying the `agy`
   binary or its language server.
2. **Buffer streaming.** `agy` asks for `streamGenerateContent?alt=sse`; the bridge calls the
   upstream non-streaming endpoint and emits one complete SSE event. Function calls arrive in
   one chunk, which is valid per the Gemini streaming docs.
3. **Normalize tools.** Small models often emit `path` / `command` / `agent_name` instead of
   the exact schema names. The bridge maps aliases and fills `run_command`'s required
   `toolSummary` and `WaitMsBeforeAsync`.
4. **Map tier IDs to roles.** The bridge maps the IDs observed on agy 1.5.25/1.5.27
   (`gemini-3.8-flash`, `gemini-4-argon`, plus prefix fallbacks) to `fast` / `strong`.
   The roles are resolved to the user's own 9router model IDs from
   `~/.config/agy9/config.json`.
5. **Keep the session model separate.** `agy9-fast` / `agy9-strong` are generated session
   aliases; the subagent tiers go through the tier map. This allows a fast session with a
   strong reviewer.

## End-to-end verification

Test config used on this machine:

```json
{ "models": { "fast": "haiku", "strong": "sonnet" } }
```

Command:

```bash
./bin/agy9 --combo fast -p \
  "Panggil invoke_subagent dengan TypeName 'implementer' ... TIER2_IMPL ... \
   TypeName 'reviewer' ... TIER2_REV ..."
```

Result:

```
implementer -> TIER2_IMPL
reviewer    -> TIER2_REV
```

Bridge log:

```
haiku -> haiku OK              # fast model
gemini-4-argon -> sonnet OK   # reviewer (pro) -> strong
gemini-3.8-flash -> haiku OK  # implementer (flash) -> fast
```

Tool test:

```bash
./bin/agy9 --combo fast -p "Baca hello.txt dengan read_file. Balas isinya."
# hello.txt contained HELLO_9ROUTER
# output: HELLO_9ROUTER
```

A `run_command` test also returned the real command output after argument normalization.

## MCP role tools

A global `agy9-roles` MCP server (in `~/.gemini/config/mcp_config.json`) was discovered —
schema files were written under `~/.gemini/antigravity-cli/mcp/agy9-roles/` — but the agent
could not call it:

```
invalid tool call error (invalid_args) tool agy9_implementer is not enabled for server agy9-roles
```

This is the same agy MCP enablement/budget behavior seen with other large MCP setups. The
same server definition placed in a **workspace** `.agents/mcp_config.json` worked:

```
native parent gemini-4-neon-high
  -> agy9_implementer (MCP tool)
  -> agy9-role implementer
  -> agy9-fast -> haiku
  -> E2E_MCP_IMPL
```

So the project installs `agy9-add-roles-mcp` to write the workspace-local server, and does not
rely on the global MCP slot.

The first end-to-end test in `/tmp` hung because the headless role process waited for a write
permission prompt (the workspace was not trusted). `agy9-role` now passes
`--dangerously-skip-permissions` to the role subprocess by default. Re-test with a native
`gemini-4-hydrogen-high` parent: the role created `/tmp/agy9-roles-test/sum.js`, ran
`node` (`ADD_TEST: 5`), committed, and returned `SMOKE_IMPL_OK`. The parent stayed on
Hydrogen.

## Alternatives considered

- **`model: inherit` only.** Works, but every subagent uses the session model. No fast
  implementer + strong reviewer.
- **Two agy sessions.** Run implementer and reviewer as separate `agy --model` processes.
  Works, but loses native `invoke_subagent` orchestration.
- **Patch the language server** (similar to `antigravity-add-model` PR #12). More powerful, but
  brittle and heavier. The bridge approach keeps `agy` untouched.
- **Use 9router's Gemini endpoint directly.** Fails because tools are not forwarded.

## References

- Antigravity custom subagents: https://antigravity.google/docs/subagents/
- Antigravity settings / custom models: https://antigravity.google/docs/settings/
- Antigravity CLI reference: https://antigravity.google/docs/cli/reference/
- Gemini API function calling: https://ai.google.dev/gemini-api/docs/function-calling
- Gemini API streaming: https://ai.google.dev/gemini-api/docs/generate-content/text-generation
- agy issue #1195 (subagent Model override): https://github.com/google-antigravity/antigravity-cli/issues/1195
- agy issue #1270 (tier-only agent models): https://github.com/google-antigravity/antigravity-cli/issues/1270
- agy issue #1237 (model selection for subagents): https://github.com/google-antigravity/antigravity-cli/issues/1237
- antigravity-add-model PR #12 (custom subagent models via proxy): https://github.com/vahapogut/antigravity-add-model/pull/12
- 9router: https://github.com/decolua/9router