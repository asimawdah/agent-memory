# Agent Memory — one-time setup prompt

Give this entire prompt to your AI coding agent from the project you want to connect.

---

You are setting up **Agent Memory**, a local-first persistent memory service for AI coding agents.

Repository: https://github.com/asimawdah/agent-memory

## Goal

Set up Agent Memory so that you, the AI agent, automatically use it. The developer must not need to run memory commands, maintain memory files, or manually ask you to remember things.

## Setup requirements

1. Inspect the current agent, its supported MCP configuration format, the current project root, and the machine's available Python environment/package runner.
2. Configure Agent Memory as a project-scoped stdio MCP server using the published repository source:
   - Package source: `git+https://github.com/asimawdah/agent-memory.git`
   - MCP entry point: `agent-memory mcp`
   - Project root: the current workspace (use the agent's supported workspace variable if available; otherwise use the absolute current project path).
   - Shared database: use Agent Memory's default per-user local database. Do not create a database inside the repository.
3. Prefer an already-installed compatible runner such as `uvx`. The canonical stdio configuration shape is:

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

   Replace the project path with the actual workspace path. If `uvx` is unavailable, choose the least intrusive supported package runner for this machine. Do not ask the developer to type commands. Use your own permitted setup capabilities. Do not install unrelated packages.
4. Edit only the correct configuration file for the detected agent. Preserve all existing MCP servers, settings, comments, and unrelated configuration. Never replace the whole config with a minimal example.
5. Add the repository's automatic-use instructions to the agent's project instruction file:
   - Codex: `AGENTS.md`
   - Claude Code: `CLAUDE.md` or the supported project rules mechanism
   - Cursor: `.cursor/rules/agent-memory.mdc`
   - OpenCode: `AGENTS.md` or its supported project instructions
   - Other agents: use their native persistent project-instructions mechanism.
   Create only the relevant instruction file and avoid duplicating conflicting rules.
6. If the agent cannot configure MCP or install dependencies itself, explain exactly which capability is missing. Do not pretend setup succeeded.

## Required agent behavior

Add concise instructions that make these behaviors mandatory:

- At the beginning of every new task, call `memory_begin_task` with a concise description of the task. Read its returned context before exploring the codebase. The MCP process maintains the index in the background; this call retrieves relevant memories and code.
- During work, use `memory_get_context`, `memory_search_code`, and `memory_recall` when additional historical or code context is needed. Do not rescan the entire repository when targeted memory retrieval is sufficient.
- At the end of every meaningful task, call `memory_finish_task`. Save only durable information: architectural decisions, important implementation details, conventions, root causes and fixes, non-obvious pitfalls, and unresolved work.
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
- Verify the MCP configuration is valid using the agent's supported mechanism. If a restart/reload is required, tell the developer that the one-time reload is needed.
- Finish by reporting the exact files changed and whether the MCP connection is active. Distinguish configured from verified.

Perform the setup now. Do not merely explain how the developer could do it.
