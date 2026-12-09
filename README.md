# agy-9router

[![ci](https://github.com/raflyiswadii/agy-9router/actions/workflows/ci.yml/badge.svg)](https://github.com/raflyiswadii/agy-9router/actions/workflows/ci.yml)

Run **Antigravity CLI (`agy`) subagents on 9router models** — with working tool calls.

`agy` supports custom Gemini-compatible models, but its native subagents only accept the
model tiers `inherit`, `flash`, and `pro`. 9router exposes model IDs that are local to each
installation. This project connects the two with a small local bridge:

```
agy (Gemini API)  ->  agy9 bridge  ->  9router (OpenAI API)  ->  provider
                         |  auth rewrite
                         |  Gemini <-> OpenAI messages
                         |  tool calls + tool results
                         |  tier -> role -> your 9router model
```

No patching of `agy`. No modification of `settings.json`. The bridge runs on localhost.

## Model names are yours

9router model names are **not universal**. `haiku` and `sonnet` are one user's local combo
aliases, not a standard. This project therefore works with two roles:

| Role | Intended use | Where it is configured |
|---|---|---|
| `fast` | implementer, mechanical edits | `models.fast` in `~/.config/agy9/config.json` |
| `strong` | reviewer, adversarial checks | `models.strong` in the same file |

Examples:

```json
{ "models": { "fast": "haiku",  "strong": "sonnet" } }
```

if your 9router has those combo aliases, or:

```json
{ "models": { "fast": "openai/gpt-6-luna", "strong": "anthropic/claude-sonnet-4.6" } }
```

if your 9router exposes provider-prefixed IDs. The bridge sends whatever strings you put
there to 9router's `/v1/chat/completions`.

## Three ways to use it

`agy` has **one global model endpoint**, so native parent + native `invoke_subagent` on 9router
is not supported without patching. These are the workable shapes.

### 1. MCP role tools (recommended for a native parent)

Parent stays on any native Antigravity model and can be changed freely with `/model`. A
workspace MCP server exposes `agy9_implementer` and `agy9_reviewer`; each runs `agy9-role`
in a separate process on 9router.

Why workspace-local: agy's global MCP config can silently disable new tools when the tool
budget is full. A project-local `.agents/mcp_config.json` reliably exposes these two tools.

```bash
bash scripts/install.sh
agy9-add-roles-mcp /path/to/project

cd /path/to/project
agy --model gemini-4-neon-high
# then ask the parent:
# "Use agy9_implementer with task ..."
```

- `agy9_implementer` -> `fast` -> your 9router model
- `agy9_reviewer` -> `strong` -> your 9router model
- Parent model and `/model` are untouched.
- This is MCP tooling, not `/agents` or native `invoke_subagent`.
- The global MCP server is not used; remove it if you added it earlier.

Verified: native parent `gemini-4-neon-high` called `agy9_implementer`;
`agy9-fast -> haiku` returned `E2E_MCP_IMPL`. The parent stayed native.

Also verified with a native `gemini-4-hydrogen-high` parent: the role created
`/tmp/agy9-roles-test/sum.js`, ran the Node check (`ADD_TEST: 5`), committed, and returned
`SMOKE_IMPL_OK`. The parent remained on Hydrogen.

`agy9-role` runs headless, so it passes `--dangerously-skip-permissions` to the **role
subprocess** by default. The parent is unaffected. Set `AGY9_ROLE_SKIP_PERMISSIONS=0` to
disable it, but then run the role in a trusted workspace or it may wait for a permission
prompt.

### 2. Unified mode (`agy9`)

Parent and subagents both use 9router. The parent is `agy9 fast` / `agy9 strong`, and the
native subagent tiers map to the same roles.

```bash
agy9                 # parent fast -> your fast 9router model
agy9 --combo strong  # parent strong -> your strong 9router model
```

### 3. Split mode (native parent + shell role commands)

Parent stays on a native Antigravity model. Implementation/review work runs in a separate
`agy9-role` process on 9router. This is the closest you can get to "native parent, 9router
subagents" without patching `agy`.

```bash
# Terminal 1: native parent (normal agy, native model)
agy

# Terminal 2, or from the native parent via run_command:
agy9-role implementer --task-file /tmp/task.md --workdir /path/to/repo
agy9-role reviewer --task-file /tmp/review.md --workdir /path/to/repo
```

- `agy9-role` starts its own bridge and uses your `fast` / `strong` roles.
- The parent process is untouched; it keeps the native model and account.
- This is not native `invoke_subagent`; it is a separate process per role.
- Install the `agy9-delegate` skill with `bash scripts/install.sh --with-skill` so the native
  parent can discover and run this workflow.

Verified split mode: native parent `gemini-4-neon-high` ran `agy9-role implementer` through
its `run_command` tool; the role used `agy9-fast -> haiku` and returned
`NATIVE_PARENT_IMPL`. The parent stayed on the native model.

## Verified

Tested on Linux with **agy 1.5.25 and 1.5.27** and **9router 0.5.128**.

| Agent | agy tier | agy resolves tier to | Config role | Test-machine model |
|---|---|---|---|---|
| `implementer` | `flash` | `gemini-3.8-flash` (or `gemini-flash-latest`) | `fast` | `haiku` |
| `reviewer` | `pro` | `gemini-4-argon` | `strong` | `sonnet` |
| session model | `agy9-fast` / `agy9-strong` | custom alias | `fast` / `strong` | `haiku` / `sonnet` |

Tool calls verified end-to-end: `read_file`, `run_command`, `invoke_subagent`, and
`send_message`. A subagent dispatch returned its expected marker, and a file read returned
the real file content.

MCP role tools verified: native parent `gemini-4-neon-high` called `agy9_implementer`;
`agy9-fast -> haiku` returned `E2E_MCP_IMPL`. The parent stayed native. The workspace server
was used because agy's global MCP config can drop new tools when the tool budget is full.

The test machine's 9router resolved `haiku` to `qwen3.8-flash` and `sonnet` to
`deepseek-v4.1-flash-1017`. Those upstream choices are 9router's; they are not hardcoded here.

## Quick start

Requirements: Linux or macOS, Python 3.10+, `curl`, a running 9router instance, and a
signed-in `agy`.

```bash
git clone https://github.com/raflyiswadii/agy-9router.git
cd agy-9router

# Installs the bridge + launchers + agent prompts.
# Optional: --with-agents (native agent files), --with-skill (split-mode skill).
bash scripts/install.sh

# Fill in your own 9router model IDs.
$EDITOR ~/.config/agy9/config.json
#   "models": { "fast": "...", "strong": "..." }

mkdir -p ~/.config/agy9
cp ~/.config/agy9/env.example ~/.config/agy9/env
$EDITOR ~/.config/agy9/env          # set NINEROUTER_API_KEY
chmod 600 ~/.config/agy9/env

agy9 doctor

# MCP role tools (recommended: native parent + 9router roles)
agy9-add-roles-mcp /path/to/project
cd /path/to/project
agy --model gemini-4-neon-high
# ask the parent: "Use agy9_implementer with task ..."

# Unified mode (parent + subagents both on 9router)
agy9 --combo fast
```

If `~/.local/bin` is not in your `PATH`, call the launcher by its absolute path.

## Usage

```bash
agy9 --combo fast                  # interactive TUI on your fast role
agy9 --combo strong                # interactive TUI on your strong role
agy9 --combo fast -p "hello"       # headless prompt
agy9 --combo fast --model agy9-strong   # explicit role model wins
agy9 stop                          # stop the background bridge
agy9 doctor                        # check agy, 9router, key, config, bridge
```

All unrecognised arguments are passed straight to `agy`.

### Which model is the parent? (unified mode)

When you run `agy9`, the parent/session model is whatever is selected in `/model`:

| Selection | Parent model |
|---|---|
| `agy9 fast` | your `models.fast` 9router model |
| `agy9 strong` | your `models.strong` 9router model |

You can switch the parent with `/model` or start directly with `--combo fast` /
`--combo strong`.

The native Gemini entries in the same picker are **not supported in `agy9` mode**. `agy9`
sets `GOOGLE_GEMINI_BASE_URL` for the whole process, so every model request goes through
the bridge. Selecting a native model such as `Gemini 4 Neon` returns a clear error
(`native Antigravity model ... use agy9-fast or agy9-strong`). If you want the real
Antigravity-hosted Gemini models, run plain `agy` without `agy9`; the 9router subagent
bridge is then off.

### Why does the picker say 512K?

`agy` shows `512K` for its native models and for the BYOM placeholder it uses for custom
models. The generated settings set `maxTokens: 1000000` for `agy9-fast` / `agy9-strong`,
and the agy log confirms `max_tokens:1000000`. The bridge does not truncate prompts. The
effective context is whatever the upstream 9router model supports; the `512K` label is
Antigravity's UI metadata, not a limit enforced by this project.

In MCP and split mode, the parent is a **native** agy model. Its context is whatever agy
reports for that native model (for example `512K` for Neon on this build), not the 1M
setting used by the 9router custom models.

To change what `fast` or `strong` means, edit `~/.config/agy9/config.json`. The bridge
reads that file at startup, so run `agy9 stop` before starting again after an edit.

To add another parent role:

```json
{
  "models": {
    "fast": "haiku",
    "strong": "sonnet",
    "coder": "openai/gpt-6.1-sol"
  },
  "aliases": {
    "agy9-fast": "fast",
    "agy9-strong": "strong",
    "agy9-coder": "coder"
  }
}
```

Then run `agy9 --combo coder`.

### Native subagents (unified mode)

The bridge maps agy's tier-resolved Gemini IDs to your configured roles. With agents that
declare:

```yaml
model: flash   # implementer
model: pro     # reviewer
```

the requests become:

```
flash -> gemini-3.8-flash -> fast   -> models.fast
pro   -> gemini-4-argon   -> strong -> models.strong
```

The included `config/agents/implementer.md` and `reviewer.md` are ready to use. Install them
with `bash scripts/install.sh --with-agents`, or point your own agents at `flash` / `pro`.
Skip `--with-agents` if you already have agents with those names (for example, in a plugin).

If you prefer all subagents on the same model, use `model: inherit` and start agy with
`--combo fast` or `--combo strong`.

## Configuration

`~/.config/agy9/config.json`:

```json
{
  "models": {
    "fast": "your-fast-9router-model",
    "strong": "your-strong-9router-model"
  },
  "aliases": {
    "agy9-fast": "fast",
    "agy9-strong": "strong"
  },
  "tier_map": {
    "gemini-3.8-flash": "fast",
    "gemini-flash-latest": "fast",
    "gemini-flash-lite-latest": "fast",
    "gemini-4-argon": "strong",
    "gemini-pro-latest": "strong"
  }
}
```

- `models.fast` / `models.strong` are required. These are **your** 9router model IDs.
- `aliases` are the names agy sees as custom models. The launcher generates the agy settings
  overlay from these; `agy9 --combo fast` selects `agy9-fast`.
- `tier_map` translates the IDs agy uses for subagent tiers into roles. If a future `agy`
  release resolves `flash`/`pro` to new IDs, add them here.
- Environment overrides: `AGY9_FAST_MODEL`, `AGY9_STRONG_MODEL`.
- Other paths: `AGY9_CONFIG`, `AGY9_ENV_FILE`, `AGY9_CACHE_DIR`.

The env file (`~/.config/agy9/env`) holds only connection details:

```bash
NINEROUTER_API_KEY=...
NINEROUTER_BASE_URL=http://127.0.0.1:20128
BRIDGE_PORT=20129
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
6. **Tier mapping.** `agy` resolves `flash` / `pro` to Gemini model IDs. The bridge maps those
   IDs to the `fast` / `strong` roles and then to your configured 9router model IDs.
7. **Response translation.** OpenAI text and `tool_calls` become Gemini `text` and
   `functionCall` parts.

Streaming requests receive a **single SSE event** with the complete response. It is functional,
but not token-by-token streaming.

## Why not just use 9router's Gemini endpoint?

Because it does not forward function declarations reliably. A direct
`POST /v1beta/models/<model>:generateContent` with `tools` returned a model that said it had
no such tool. The same model through `/v1/chat/completions` returned a proper `tool_calls`
array. The bridge uses the OpenAI endpoint and translates.

## Limitations

- **Version-sensitive tier IDs.** `agy` 1.5.x maps `flash` to `gemini-3.8-flash` and `pro` to
  `gemini-4-argon` on the test machine. A future update can change this. Add the new IDs to
  `tier_map`.
- **Buffered streaming.** The bridge waits for the upstream completion and sends one SSE event.
- **Split mode is process-based.** `agy9-role` runs a separate `agy9` process; it does not use
  native `invoke_subagent`. One process cannot mix a native parent with 9router subagents
  because `agy` has a single global model endpoint.
- **9router must support tools for the chosen model.** Verified with the model IDs used on the
  test machine.
- **Not affiliated with Google.** This is an unofficial integration. Check Antigravity's terms
  before using it, and use it at your own risk.
- **Localhost only.** The bridge binds `127.0.0.1` by default. Do not expose it to a network.

## Security

- The bridge listens on `127.0.0.1` by default.
- The API key comes from the environment; keep `~/.config/agy9/env` at mode `600`.
- Bridge logs contain model names and HTTP statuses, not prompts or completions.
- The launcher generates a session-only settings file and never edits your global
  `settings.json`.
- `agy9-role` auto-approves tools inside the role subprocess
  (`--dangerously-skip-permissions`) because it runs headless. The parent session is not
  affected. Review the task brief before delegating; set `AGY9_ROLE_SKIP_PERMISSIONS=0`
  to require a trusted workspace instead.

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall bridge
```

Optional integration smoke test (requires 9router + key):

```bash
./bin/agy9 --combo fast -p "Baca README.md dengan read_file. Balas judulnya."
```

## Credits

- [Antigravity CLI](https://antigravity.google/docs/cli/reference/) for the Gemini API surface.
- [9router](https://github.com/decolua/9router) for the OpenAI-compatible gateway.
- [Gemini API function calling](https://ai.google.dev/gemini-api/docs/function-calling) for the
  wire format.
- [antigravity-add-model](https://github.com/vahapogut/antigravity-add-model) for prior art on
  custom subagent model routing.

MIT licensed. See [LICENSE](LICENSE).