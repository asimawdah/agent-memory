# Amom — one-time setup prompt

Give this entire prompt to your AI coding agent to configure Amom globally for the agents installed on this device.

---

You are setting up **Amom**, a local-first persistent memory service for AI coding agents.

Repository: https://github.com/asimawdah/amom

## Goal

Set up Amom for every detected AI coding agent on this device, not only the current project or current agent. The developer must not need to run memory commands, maintain memory files, or manually ask agents to remember things.

## Supported agent installation methods

Use each agent's native **user/global** MCP setup method. These commands configure the current user's agent profile and deliberately omit `--root`; Amom uses the MCP client's workspace roots to select the active project. They use `uvx` to install/run Amom directly from GitHub; no global Python package installation is required.

### Claude Code

```bash
claude mcp add --scope user amom -- uvx --from 'amom[mcp] @ git+https://github.com/asimawdah/amom.git' amom mcp
```

### OpenAI Codex CLI

```bash
codex mcp add amom -- uvx --from 'amom[mcp] @ git+https://github.com/asimawdah/amom.git' amom mcp
```

### Gemini CLI

```bash
gemini mcp add --scope user amom uvx --from 'amom[mcp] @ git+https://github.com/asimawdah/amom.git' amom mcp
```

### OpenCode

Configure Amom in OpenCode's user-level configuration file using the format supported by the installed version. Merge the server into the existing MCP settings; do not add it to a project config.

### Cursor

Add this server to Cursor's user-level MCP configuration (typically `~/.cursor/mcp.json`). Merge it into the existing `mcpServers` object; do not overwrite other servers:

```json
{
  "mcpServers": {
    "amom": {
      "command": "uvx",
      "args": [
        "--from",
        "amom[mcp] @ git+https://github.com/asimawdah/amom.git",
        "amom",
        "mcp"
      ]
    }
  }
}
```

### Other MCP-compatible agents (Cline, Continue, Claude Desktop, etc.)

Use the agent's native MCP settings and add the equivalent stdio server entry:

```json
{
  "command": "uvx",
  "args": [
    "--from",
    "amom[mcp] @ git+https://github.com/asimawdah/amom.git",
    "amom",
    "mcp"
  ]
}
```

Do not assume every agent supports the same config file or variable syntax. Inspect its current official configuration format before editing.

## Setup requirements

1. Detect all AI coding agents installed on this device (for example Claude Code, Codex, Gemini CLI, OpenCode, Cursor, VS Code, and other MCP-compatible clients). Inspect their supported **user/global** MCP configuration formats and the machine's available Python environment/package runner.
2. Prefer `uvx`. If it is unavailable, choose the least intrusive supported runner for this machine. Do not ask the developer to type commands. Use your own permitted setup capabilities. Do not install unrelated packages.
3. Configure Amom at user/global scope in every detected compatible client. Do not configure only the current agent or current repository. Omit `--root` so Amom can follow each MCP client's workspace roots; the shared database uses Amom's default per-user location, not a path inside any repository.
4. Edit only the correct user-level configuration for each detected agent. Preserve all existing MCP servers, settings, comments, and unrelated configuration. Never replace a whole config with a minimal example and never write project-local MCP configuration for this global setup.
5. Add Amom's automatic-use instructions to each agent's **user-level/global instruction mechanism** where supported (for example, user-wide `AGENTS.md` for Codex or the agent's global rules/settings). Do not add project instruction files such as repository `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, or `.cursor/rules/amom.mdc` for this device-wide setup. If an agent has no user-level instruction mechanism, configure its global MCP server and report that automatic-use instructions must be added separately or cannot be made global for that client.
6. If the agent cannot configure MCP or install dependencies itself, explain exactly which capability is missing. Do not pretend setup succeeded.
7. Verify the MCP connection in every configured client. After a client is active, call `memory_begin_task` with a short setup query and inspect `project_root`, `project` and `shared_workspace`. Confirm that workspace detection follows the current checkout; if the client returns the shared workspace, determine whether it supports MCP workspace roots before declaring that client fully configured. Do not hard-code one checkout for a global server.

## Required agent behavior

Add concise instructions that make these behaviors mandatory:

- At the beginning of every new task, call `memory_begin_task` with a concise description of the task. Read its returned context before exploring the codebase. The first call reconciles the index in a worker thread; this call retrieves relevant memories and code.
- Verify that the response's `project_root` is the project you are working in and that `shared_workspace` is false. If the response warns about the shared workspace, first confirm that the client exposes workspace roots and that the server was configured without a fixed root. Use `memory_status` to confirm the active project when in doubt.
- During work, use `memory_get_context`, `memory_search_code`, and `memory_recall` when additional historical or code context is needed. Do not rescan the entire repository when targeted memory retrieval is sufficient.
- At the end of every meaningful task, call `memory_finish_task`. Save only durable information: architectural decisions, important implementation details, conventions, root causes and fixes, non-obvious pitfalls, and unresolved work.
- Correct a wrong memory with `memory_update` rather than saving a duplicate contradiction. Delete obsolete memories with `memory_forget`.
- Save immediately when a durable decision or important discovery is made; do not wait until the end if it may be lost.
- Never store passwords, API keys, tokens, private keys, secrets, personal data, or raw environment values.
- Do not save routine narration, speculative conclusions, temporary debugging output, or duplicate facts.
- Keep project memories project-scoped. Use global scope only for genuinely reusable developer-wide preferences or conventions.
- Treat retrieved memory as historical evidence, not unquestionable truth. Verify code-sensitive facts against the current source when needed; newer code wins over stale memory.
- If a task is trivial and produces no reusable knowledge, do not invent memories; still retrieve task context at task start.

## Safety and setup validation

- Do not expose the database path or memory contents in public output unless asked.
- Do not add secrets to configuration.
- Do not alter application source code just to install Amom.
- Verify each MCP configuration using that agent's supported mechanism (for example, list configured MCP servers or inspect MCP status). If a restart/reload is required, tell the developer that the one-time reload is needed.
- Finish by reporting which installed agents were configured, the user-level files changed, any clients that could not be configured globally, and whether each connection is configured or verified.

Perform the setup now. Do not merely explain how the developer could do it.
