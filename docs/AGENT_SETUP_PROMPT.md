# Agent Memory — one-time setup prompt

Give this entire prompt to your AI coding agent from the project you want to connect.

---

You are setting up **Agent Memory**, a local-first persistent memory service for AI coding agents.

Repository: https://github.com/asimawdah/agent-memory

## Goal

Set up Agent Memory so that you, the AI agent, automatically use it. The developer must not need to run memory commands, maintain memory files, or manually ask you to remember things.

## Supported agent installation methods

Use the native MCP setup method for the agent that is currently running. These commands are intended to be run by the agent in the current project directory. They use `uvx` to install/run Agent Memory directly from GitHub; no global package installation is required.

### Claude Code

```bash
claude mcp add --scope project agent-memory -- uvx --from git+https://github.com/asimawdah/agent-memory.git agent-memory mcp --root "$PWD"
```

### OpenAI Codex CLI

```bash
codex mcp add agent-memory -- uvx --from git+https://github.com/asimawdah/agent-memory.git agent-memory mcp --root "$PWD"
```

### Gemini CLI

```bash
gemini mcp add agent-memory uvx --from git+https://github.com/asimawdah/agent-memory.git agent-memory mcp --root "$PWD"
```

### OpenCode

```bash
opencode mcp add agent-memory -- uvx --from git+https://github.com/asimawdah/agent-memory.git agent-memory mcp --root "$PWD"
```

### Cursor

Add this server to `.cursor/mcp.json` in the project. Merge it into the existing `mcpServers` object; do not overwrite other servers. Replace the example path with the absolute path of the current project:

```json
{
  "mcpServers": {
    "agent-memory": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/asimawdah/agent-memory.git",
        "agent-memory",
        "mcp",
        "--root",
        "/absolute/path/to/current/project"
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
    "git+https://github.com/asimawdah/agent-memory.git",
    "agent-memory",
    "mcp",
    "--root",
    "/absolute/path/to/current/project"
  ]
}
```

Do not assume every agent supports the same config file or variable syntax. Inspect its current official configuration format before editing.

## Setup requirements

1. Detect the current agent and inspect its supported MCP configuration format, the current project root, and the machine's available Python environment/package runner.
2. Prefer `uvx`. If it is unavailable, choose the least intrusive supported runner for this machine. Do not ask the developer to type commands. Use your own permitted setup capabilities. Do not install unrelated packages.
3. Use a project-scoped MCP connection (`--root "$PWD"` or the absolute project path) so the server indexes and remembers the current workspace. The shared database should use Agent Memory's default per-user local location; do not create a database inside the repository. If the agent supports only one global MCP server, do not hard-code a catch-all workspace root: omit `--root` so the server can follow the client's workspace roots, and verify project detection as described below.
4. Edit only the correct configuration file for the detected agent. Preserve all existing MCP servers, settings, comments, and unrelated configuration. Never replace the whole config with a minimal example.
5. Add the repository's automatic-use instructions to the agent's project instruction file:
   - Codex: `AGENTS.md`
   - Claude Code: `CLAUDE.md` or the supported project rules mechanism
   - Cursor: `.cursor/rules/agent-memory.mdc`
   - OpenCode: `AGENTS.md` or its supported project instructions
   - Gemini CLI: `GEMINI.md`
   - Other agents: use their native persistent project-instructions mechanism.
   Create only the relevant instruction file and avoid duplicating conflicting rules.
6. If the agent cannot configure MCP or install dependencies itself, explain exactly which capability is missing. Do not pretend setup succeeded.
7. After the MCP connection is active, call `memory_begin_task` with a short setup query and inspect `project_root`, `project` and `shared_workspace`. If the active project is wrong, call `memory_use_project` with the absolute path and re-check. Do not declare success until the response is scoped to the current project.

## Required agent behavior

Add concise instructions that make these behaviors mandatory:

- At the beginning of every new task, call `memory_begin_task` with a concise description of the task. Read its returned context before exploring the codebase. The first call reconciles the index in a worker thread; this call retrieves relevant memories and code.
- Verify that the response's `project_root` is the project you are working in and that `shared_workspace` is false. If the response warns about the shared workspace, or points at another checkout, call `memory_use_project` with the absolute current project path and continue. Use `memory_status` to confirm the active project when in doubt.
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
- Do not alter application source code just to install Agent Memory.
- Verify the MCP configuration is valid using the agent's supported mechanism (for example, list configured MCP servers or inspect the agent's MCP status). If a restart/reload is required, tell the developer that the one-time reload is needed.
- Finish by reporting the exact files changed and whether the MCP connection is active. Distinguish configured from verified.

Perform the setup now. Do not merely explain how the developer could do it.
