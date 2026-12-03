# Agent Memory — automatic project memory

This project uses Agent Memory as its persistent local memory. The memory service is shared with other connected AI agents and projects.

## Mandatory lifecycle

1. **At the start of every task:** call MCP tool `memory_begin_task` with a concise task description. Read and apply the returned context before exploring files. The MCP process maintains the project index in the background and this tool retrieves relevant project memories and code.
2. **During the task:** use `memory_get_context`, `memory_search_code`, or `memory_recall` for targeted follow-up retrieval. Avoid repeatedly scanning the whole repository when the index can answer the question.
3. **As soon as a durable discovery or decision is made:** save it with `memory_remember` when it should survive a context reset.
4. **At the end of every meaningful task:** call `memory_finish_task` with a concise summary and any reusable decisions, discoveries, pitfalls, or unresolved work.

## What to remember

- Architecture and module responsibilities
- Important design and implementation decisions, including why they were made
- Project conventions and constraints
- Non-obvious bugs, root causes, and verified fixes
- Build, test, deployment, and integration pitfalls
- Incomplete work and the next useful step

## What not to remember

- Passwords, API keys, access tokens, private keys, secrets, raw environment values, or sensitive personal data
- Routine narration, temporary logs, speculative assumptions, and duplicate facts
- Details that are obvious from the current source and unlikely to help future tasks

## Trust and scope

- Keep memories project-scoped unless a fact is genuinely useful across unrelated projects.
- Treat memory as historical context, not authority. Verify important implementation details against current source; current code and explicit user instructions take precedence over stale memories.
- Do not claim a memory was saved unless the MCP tool confirms success.
- If the MCP service is unavailable, continue the task normally and clearly report that automatic memory was unavailable. Never fabricate retrieval or saving.
