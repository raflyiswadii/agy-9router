# agy-9router

[![ci](https://github.com/raflyiswadii/agy-9router/actions/workflows/ci.yml/badge.svg)](https://github.com/raflyiswadii/agy-9router/actions/workflows/ci.yml)

Run **Antigravity CLI (`agy`) subagents on 9router combo models** — with working tool calls.

`agy` supports custom Gemini-compatible models, but its native subagents only accept the
model tiers `inherit`, `flash`, and `pro`. 9router exposes `haiku` / `sonnet` combo aliases
through an OpenAI-compatible API. This project connects the two with a small local bridge:

```
agy (Gemini API)  ->  agy9 bridge  ->  9router (OpenAI API)  ->  provider
                         |  auth rewrite
                         |  Gemini <-> OpenAI messages
                         |  tool calls + tool results
                         |  flash -> haiku, pro -> sonnet
```

No patching of `agy`. No modification of `settings.json`. The bridge runs on localhost.

## Verified

Tested on Linux with **agy 1.5.25 and 1.5.27** and **9router 0.5.128**.

| Role | Agent tier | agy resolves tier to | Bridge maps to | Result |
|---|---|---|---|---|
| `implementer` | `flash` | `gemini-3.8-flash` (or `gemini-flash-latest`) | `haiku` | works |
| `reviewer` | `pro` | `gemini-4-argon` | `sonnet` | works |
| session model | `nine-haiku` / `nine-sonnet` | custom model | `haiku` / `sonnet` | works |

Tool calls verified end-to-end: `read_file`, `run_command`, `invoke_subagent`, and
`send_message`. A subagent dispatch returned its expected marker, and a file read returned
the real file content.

On the test machine, 9router's combo aliases resolved to:

- `haiku` -> `qwen3.8-flash`
- `sonnet` -> `deepseek-v4.1-flash-1017`

These upstream choices are 9router's; they can change.

## Quick start

Requirements: Linux or macOS, Python 3.10+, `curl`, a running 9router instance, and a
signed-in `agy`.

```bash
git clone https://github.com/raflyiswadii/agy-9router.git
cd agy-9router

# Installs the bridge + launcher, and optionally the agent templates.
bash scripts/install.sh --with-agents

mkdir -p ~/.config/agy9
cp ~/.config/agy9/env.example ~/.config/agy9/env
$EDITOR ~/.config/agy9/env          # set NINEROUTER_API_KEY
chmod 600 ~/.config/agy9/env

agy9 doctor
agy9 --combo haiku
```

If `~/.local/bin` is not in your `PATH`, call the launcher by its absolute path.

## Usage

```bash
agy9 --combo haiku                 # interactive TUI on 9router's haiku combo
agy9 --combo sonnet                # interactive TUI on 9router's sonnet combo
agy9 --combo haiku -p "hello"      # headless prompt
agy9 --combo haiku --model nine-sonnet   # explicit model wins
agy9 stop                          # stop the background bridge
agy9 doctor                        # check agy, 9router, key, bridge
```

All unrecognised arguments are passed straight to `agy`.

### Native subagents

The bridge maps agy's tier-resolved Gemini IDs to 9router aliases. With agents that declare:

```yaml
model: flash   # implementer
model: pro     # reviewer
```

the requests become:

```
flash -> gemini-3.8-flash -> haiku
pro   -> gemini-4-argon   -> sonnet
```

The included `config/agents/implementer.md` and `reviewer.md` are ready to use. Install them
with `bash scripts/install.sh --with-agents`, or point your own agents at `flash` / `pro`.
Skip `--with-agents` if you already have agents with those names (for example, in a plugin).

If you prefer all subagents on the same model, use `model: inherit` and start agy with
`--combo haiku` or `--combo sonnet`.

## Configuration

Environment (loaded from `~/.config/agy9/env` by the launcher):

| Variable | Default | Purpose |
|---|---|---|
| `NINEROUTER_API_KEY` | — | 9router API key (required) |
| `NINEROUTER_BASE_URL` | `http://127.0.0.1:20128` | 9router base URL |
| `BRIDGE_PORT` | `20129` | Local bridge port |
| `AGY9_MODEL_MAP` | `{}` | JSON overrides for model aliases |
| `AGY9_ENV_FILE` | `~/.config/agy9/env` | Env file path |

Example model-map override:

```bash
AGY9_MODEL_MAP='{"gemini-4-carbon":"sonnet","gemini-4-neon":"sonnet"}'
```

The bridge merges this over its defaults. If an `agy` update changes the tier-resolved model
IDs, add the new IDs here or update `DEFAULT_MODEL_MAP` in
`bridge/9router_gemini_bridge.py`.

Custom model aliases live in `config/settings.custom-models.json`:

```json
{
  "modelProvider": "gemini",
  "customModelsConfig": {
    "customModels": {
      "nine-haiku":  {"modelName": "gemini-api://haiku",  "label": "9Router Haiku"},
      "nine-sonnet": {"modelName": "gemini-api://sonnet", "label": "9Router Sonnet"},
      "nine-opus":   {"modelName": "gemini-api://opus",   "label": "9Router Opus"}
    }
  }
}
```

## How it works

1. **Auth rewrite.** `agy` sends `x-goog-api-key`; 9router's OpenAI endpoint expects
   `Authorization: Bearer`.
2. **Request translation.** Gemini `contents`, `systemInstruction`, `tools`, and
   `generationConfig` become OpenAI `messages`, `tools`, and sampling parameters.
3. **Tool schemas.** `agy` sends `parametersJsonSchema`; the bridge forwards it as the OpenAI
   function schema.
4. **Tool results.** `agy` puts `functionResponse` parts in a `role: "model"` turn. The bridge
   extracts them and emits OpenAI `tool` messages, so the model actually sees the output.
5. **Argument normalization.** Small models often emit `path` / `command` where `agy` requires
   `Path` / `CommandLine` / `toolSummary` / `WaitMsBeforeAsync`. The bridge maps common aliases
   and fills the required `run_command` defaults.
6. **Tier mapping.** `agy` resolves `flash` / `pro` to Gemini model IDs. The bridge maps
   `flash`-family IDs to `haiku` and `pro`/`gemini-4-*` IDs to `sonnet`.
7. **Response translation.** OpenAI text and `tool_calls` become Gemini `text` and
   `functionCall` parts.

Streaming requests receive a **single SSE event** with the complete response. It is functional,
but not token-by-token streaming.

## Why not just use 9router's Gemini endpoint?

Because it does not forward function declarations reliably. A direct
`POST /v1beta/models/haiku:generateContent` with `tools` returned a model that said it had no
such tool. The same model through `/v1/chat/completions` returned a proper `tool_calls` array.
The bridge uses the OpenAI endpoint and translates.

## Limitations

- **Version-sensitive tier IDs.** `agy` 1.5.x maps `flash` to `gemini-3.8-flash` and `pro` to
  `gemini-4-argon` on the test machine. A future update can change this. Add overrides via
  `AGY9_MODEL_MAP`.
- **Buffered streaming.** The bridge waits for the upstream completion and sends one SSE event.
- **9router must support tools for the chosen combo.** Verified with the `haiku` and `sonnet`
  aliases on 9router 0.5.128.
- **Not affiliated with Google.** This is an unofficial integration. Check Antigravity's terms
  before using it, and use it at your own risk.
- **Localhost only.** The bridge binds `127.0.0.1` by default. Do not expose it to a network.

## Security

- The bridge listens on `127.0.0.1` by default.
- The API key comes from the environment; keep `~/.config/agy9/env` at mode `600`.
- Bridge logs contain model names and HTTP statuses, not prompts or completions.
- The launcher uses `agy --settings <file>` and never edits your global `settings.json`.

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall bridge
```

Optional integration smoke test (requires 9router + key):

```bash
./bin/agy9 --combo haiku -p "Baca README.md dengan read_file. Balas judulnya."
```

## Credits

- [Antigravity CLI](https://antigravity.google/docs/cli/reference/) for the Gemini API surface.
- [9router](https://github.com/decolua/9router) for the OpenAI-compatible gateway.
- [Gemini API function calling](https://ai.google.dev/gemini-api/docs/function-calling) for the
  wire format.
- [antigravity-add-model](https://github.com/vahapogut/antigravity-add-model) for prior art on
  custom subagent model routing.

MIT licensed. See [LICENSE](LICENSE).