---
name: agy9-delegate
description: Delegate an implementation or review task to a 9router model via agy9-role while the current parent session stays on its native Antigravity model.
---
Use this when the user asks to delegate implementation or review work to a 9router
model, or when the parent session should stay on its native model.

Run the role in a separate process:

```bash
agy9-role implementer --task-file /tmp/task.md --workdir <repo>
agy9-role reviewer --task-file /tmp/review-task.md --workdir <repo>
```

Rules:
- Write the task brief to a file first; put the exact requirements, file paths, and
  acceptance checks in it.
- Capture stdout and return the role's status and output to the user.
- `agy9-role` starts its own bridge and uses `models.fast` / `models.strong` from
  `~/.config/agy9/config.json`.
- Do not start `agy9` for the parent and do not change the parent model. This skill
  exists so the parent can stay on a native Antigravity model.
- If the command fails, report the error verbatim; do not guess the result.