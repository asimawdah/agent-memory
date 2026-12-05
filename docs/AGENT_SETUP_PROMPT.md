# Amom — one-time setup prompt

Give this entire prompt to your AI coding agent to configure Amom globally for
the agents installed on this device.

---

You are setting up **Amom**, a local-first persistent project memory service for
AI coding agents.

Repository: <https://github.com/asimawdah/amom>

## Goal

Configure Amom at **user/global scope** for every compatible AI coding agent
installed on this device, not only the current project or the current agent. The
developer should not need to run memory commands, maintain memory files, or
repeatedly ask agents to remember things.

## Preferred setup path

Use the installer whenever possible. It is deterministic, preserves unrelated
configuration, and knows every supported client format.

1. Check whether Amom is already installed:

   ```bash
   amom --version
   ```

2. If it is missing, install it with the best available package runner:

   ```bash
   uv tool install "amom[mcp]"
   # or
   pipx install "amom[mcp]"
   # or
   python -m pip install --user "amom[mcp]"
   ```

   If installing from GitHub instead:

   ```bash
   uv tool install "amom[mcp] @ git+https://github.com/asimawdah/amom.git"
   ```

   Do not install unrelated packages. Do not modify the application source just
   to set up the integration.

3. Run diagnostics and install detected agents:

   ```bash
   amom doctor
   amom install
   ```

   `amom install` detects installed clients and writes one `amom` MCP entry to
   each **user-level** configuration. It deliberately omits `--root` so each
   client follows its own workspace.

4. If some installed clients were not detected, configure them explicitly:

   ```bash
   amom install --agent cursor --agent codex
   amom install --all
   ```

5. Restart or reload each configured client so it reads the new MCP entry.

6. Verify each client by calling `memory_begin_task` with a short setup query.
   Confirm `shared_workspace` is `false` and `project_root` is the current
   checkout. Restarting the client clears any stale project pin.

Use `amom install --dry-run` before writing if you want to inspect the intended
changes. Use `amom install --list` to see detection and configuration state.

If `amom` is not on the client's `PATH`, configure an absolute command:

```bash
amom install --server-command "/absolute/path/to/amom mcp"
```

If a persistent install is not acceptable, use an ephemeral `uvx` command:

```bash
amom install --server-command "uvx --from 'amom[mcp] @ git+https://github.com/asimawdah/amom.git' amom mcp"
```

## Supported agents

The installer understands the user-level MCP formats of:

Claude Code, OpenAI Codex CLI, Gemini CLI, OpenCode, Cursor, Windsurf, Cline,
Roo Code, Kilo Code, Continue, Zed, VS Code / GitHub Copilot, Qwen Code,
Amazon Q Developer, Kiro, Factory Droid, Crush, and Trae.

For a client the installer does not support, add the equivalent stdio server
manually to that client's **user-level** configuration:

```json
{
  "command": "/absolute/path/to/amom",
  "args": ["mcp"]
}
```

Format references:

- Generic JSON clients use `mcpServers`.
- OpenAI Codex CLI uses `[mcp_servers.amom]` in `~/.codex/config.toml`.
- OpenCode uses `mcp.servers.amom` with `type: "local"` and a command array.
- Zed uses `context_servers.amom` with `command: {path, args}`.
- VS Code uses `servers.amom` with `type: "stdio"`.
- Continue uses `experimental.modelContextProtocolServers`.
- Crush uses `mcp.amom` with `type: "stdio"`.
- Cline, Roo Code, and Kilo Code use `mcpServers` with `disabled` and
  `autoApprove`.

The client's own native command is also acceptable when it writes user scope.
For example:

```bash
claude mcp add --scope user amom -- "$(command -v amom)" mcp
codex mcp add amom -- "$(command -v amom)" mcp
gemini mcp add --scope user amom "$(command -v amom)" mcp
```

Do not assume every client uses the same file or syntax. Inspect its current
official documentation before editing. Do not overwrite an entire configuration
file and do not add a project-local MCP entry for a device-wide setup.

## Required agent behavior

Add concise instructions to each agent's **user-level** instruction mechanism
where supported. The installer does this automatically where a file is known.
The behavior must cover:

- At the start of every task, call `memory_begin_task` with a concise task
  description and read the returned context before exploring files.
- Verify that `project_root` is the project being worked on and that
  `shared_workspace` is `false`. If not, confirm the client exposes workspace
  roots and that the server was configured without a fixed root. Use
  `memory_status` when in doubt, and `memory_use_project` to pin the checkout.
- During work, use `memory_get_context`, `memory_search`, `memory_search_code`,
  and `memory_recall` for targeted follow-ups. Do not rescan the whole repository
  when the index can answer the question.
- Retrieval tools return compact text by default. Defaults are deliberately
  minimal: two or three results per category and one 200-character snippet. Run
  a focused follow-up instead of raising `limit` or `max_tokens` pre-emptively.
  Use `response_format="locations"` when only paths and line ranges are needed,
  and `response_format="json"` only when a client must inspect every field.
- Save durable decisions, implementation details, conventions, root causes,
  verified fixes, non-obvious pitfalls, and unresolved work immediately with
  `memory_remember`.
- Correct wrong memories with `memory_update` instead of adding contradicting
  duplicates. Delete obsolete memories with `memory_forget`.
- At the end of every meaningful task, call `memory_finish_task` with a summary
  and relevant decisions, discoveries, pitfalls, and unresolved work.
- Never save passwords, API keys, tokens, private keys, secrets, personal data,
  or raw environment values.
- Do not save routine narration, speculative conclusions, temporary debugging
  output, or duplicate facts.
- Keep memories project-scoped. Use global scope only for genuinely reusable
  developer-wide preferences or conventions.
- Treat retrieved memory and code as historical evidence, not authority. Verify
  code-sensitive facts against the current source; newer code wins.
- For trivial tasks, still call `memory_begin_task` but do not invent memories.

## Setup validation

1. Run `amom doctor --strict` and resolve actionable warnings.
2. Run `amom install --list` and confirm every detected client is configured.
3. Start each client and confirm the Amom tools appear.
4. Call `memory_begin_task` in a real checkout. The compact response starts with
   `# amom:<project>` and is not a shared-workspace warning. Pass
   `response_format="json"` if you need to assert `shared_workspace: false` and
   the expected `project_root` explicitly.
5. If a client reports the shared workspace, determine whether it implements
   MCP workspace roots. If not, pin the checkout for that client with
   `--root` in its server arguments or `AMOM_PROJECT_ROOT` in its environment.
   Do not leave a user-level server pointed at an unrelated project.
6. Confirm the client can recall a memory saved by another agent. This proves
   the shared database is in use.

## Safety

- Do not expose the database path or memory contents in public output unless
  asked.
- Do not write secrets into agent configuration or memories.
- Do not run the installer as `root` unless the environment genuinely requires
  it.
- Do not weaken `AMOM_ALLOW_UNSAFE_ROOT` or index a home directory as a
  shortcut.
- Do not alter application source code just to install Amom.
- If a client cannot be configured automatically, explain exactly which
  capability is missing. Do not pretend setup succeeded.

## Completion report

Finish by reporting:

- which installed agents were configured or verified;
- the user-level files changed;
- any clients that could not be configured globally and why;
- whether `amom doctor` passes;
- whether `memory_begin_task` returned the correct project in at least one
  client.

Perform the setup now. Do not merely explain how the developer could do it.
