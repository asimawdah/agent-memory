# Troubleshooting

Start with diagnostics:

```bash
amom doctor
amom install --list
amom status
```

`amom doctor --strict` exits non-zero when it finds a warning, which is useful
in scripts. The report names the database path, the resolved server command, and
each agent's detection/configuration state.

## `amom: command not found`

The package installed into a location that is not on `PATH`.

For `uv tool install`, the executable is usually in `~/.local/bin`:

```bash
uv tool update-shell
# restart the shell, then:
command -v amom
```

For `pipx`:

```bash
pipx ensurepath
# restart the shell
```

For a plain `pip install`, check the environment's scripts directory:

```bash
python -m site --user-base
```

Or run the module directly:

```bash
python -m amom --version
```

## `MCP support is optional` or `No module named 'mcp'`

The base install does not include the MCP dependency.

```bash
python -m pip install "amom[mcp]"
# or
uv tool install --force "amom[mcp]"
# or
pipx install --force "amom[mcp]"
```

Then run `amom doctor` and confirm `mcp_available: true`.

## An agent does not list Amom tools

1. Confirm the entry was written:

   ```bash
   amom install --list
   ```

2. Open the client's user-level configuration and check that the `amom` entry
   exists. See the paths in [INSTALL.md](INSTALL.md#supported-agents).
3. Restart or reload the client. Most clients only read MCP configuration at
   startup.
4. Confirm the command in the entry is executable:

   ```bash
   /absolute/path/to/amom --version
   ```

5. GUI clients often have a smaller `PATH` than your shell. Use an absolute
   command path:

   ```bash
   amom install --server-command "/absolute/path/to/amom mcp"
   ```

6. Some clients require you to enable the server in a server list or trust
   prompt after it is configured.

## The agent reports the shared workspace

A compact response that starts with a `!` warning about the shared workspace —
or `shared_workspace: true` in `response_format="json"` — means Amom could not
determine a real checkout and fell back to its installer workspace. The response
includes a warning and the shared workspace is never indexed automatically.

Fix it in one of these ways:

- Call `memory_begin_task` again with the absolute checkout path:

  ```
  memory_begin_task(project_root="/absolute/path/to/checkout", query="...")
  ```

- Pin the session once:

  ```
  memory_use_project(project_root="/absolute/path/to/checkout")
  ```

- Configure the server without `--root` so it can follow the client's workspace
  roots. This is the default for `amom install`.
- If the client does not implement MCP workspace roots, pin the checkout in the
  client's server arguments or set `AMOM_PROJECT_ROOT` for that server process.

Check `project_source` to see which mechanism selected the root. `configured`
means the server fell back to its own configured root; `client-root` means the
client supplied the workspace.

## The agent uses the wrong project

Common causes:

- The server was launched with a fixed `--root` from a previous project. Remove
  it from the user-level configuration.
- `AMOM_PROJECT_ROOT` or the legacy `AGENT_MEMORY_PROJECT_ROOT` is set in the
  environment the client launches.
- The session was pinned earlier with `memory_use_project` or an explicit
  `project_root`.
- The client reports multiple workspace roots and the expected one is not the
  current or configured root.

Use `memory_status` to inspect the active root, then pin the correct one with
`memory_use_project`. A pin lasts for that MCP session; restarting the client
clears it.

## Search returns nothing

- Confirm the project is registered and indexed:

  ```bash
  amom status
  amom index
  ```

- Confirm you are querying the same database the agent uses. `amom doctor` and
  `amom status` print the path; compare it with `AMOM_DB` and the MCP server
  arguments.
- Use terms that appear in the code or memory. Retrieval is lexical; a
  paraphrase with no shared words will not match. Try an exact symbol name, a
  file path fragment, or a distinctive error string.
- Remove stopwords from the query if it is mostly natural language. A query
  such as "how do I fix the thing" carries almost no searchable signal.
- Check whether the file is ignored. Files without a recognized language,
  files over the size limit, binary or non-UTF-8 files, `.gitignore` matches,
  and credential-like files are skipped.
- Confirm FTS5 is available:

  ```bash
  amom doctor
  ```

  `sqlite_fts5` must be `true`.

- A project with zero indexed files returns no code hits. Run `amom index` and
  inspect `scanned` and `skipped`.

## Results are truncated or too short

Compact output is minimal by design: two or three hits per category, one
200-character snippet, and 160-character memories. A trailing `…` means the
hard character budget stopped the response.

- Run a narrower follow-up instead of raising `limit` or `max_tokens`
  pre-emptively.
- Request `response_format="json"` with a higher `limit` when a client needs the
  full envelope.
- Use `response_format="locations"` when paths and line ranges are enough; it is
  cheaper but has no snippets.
- `include_content=true` returns full chunks and is an explicit opt-in.
- If the exact range is known, open the returned path directly instead of
  searching again.

## Results are stale

- Run `amom index` manually.
- If `amom watch` is running, check standard error for refresh failures.
- The indexer uses file size and modification time as a cheap first check, then
  SHA-256 to confirm content changes. A tool that preserves both metadata values
  while changing content can delay detection until the metadata changes.
- Network filesystems and clock skew can make modification times unreliable.
  Keep the database and checkout on local storage.
- Confirm the agent is querying the same database. A second database is the most
  common cause of "it works in the terminal but not in the editor".

## `database is locked`

Amom sets WAL mode and a 30-second busy timeout, and serializes index refreshes
with a per-project lock file. Persistent lock errors usually mean one of:

- the database is on a network filesystem that does not implement POSIX locking
  correctly;
- another process holds a long write transaction;
- a backup or sync tool is copying the database while it is open;
- the same database is opened through different paths that do not resolve to
  the same file (for example a symlink and its target).

Use a local disk and one canonical database path. Do not copy or edit the
database while agents are writing. For an offline inspection, copy the
`.sqlite3`, `-wal`, and `-shm` files together while Amom is stopped, or use
`sqlite3`'s backup command.

## Permission denied

- The database directory must be writable by the user running Amom. The default
  is under the platform user-data directory.
- If `AMOM_DB` points into a protected directory, choose another location.
- Container and sandbox environments may block access to the home directory or
  to the database path. Mount a writable directory and set `AMOM_DB`.
- The indexer needs read access to the checkout. Files it cannot read are
  skipped.

## SQLite does not provide FTS5

The Python build was compiled without FTS5. Options:

- Use the official python.org installer or a distribution package that enables
  FTS5.
- Use a Python from `uv`, `pyenv`, or your package manager that includes FTS5.
- Check with:

  ```bash
  python -c "import sqlite3; c=sqlite3.connect(':memory:'); c.execute('CREATE VIRTUAL TABLE t USING fts5(x)'); print('OK')"
  ```

Amom cannot provide code or memory search without FTS5.

## The installer refuses to update a config

`amom` will not overwrite a file it cannot parse as JSON, JSONC, or TOML. It
reports the path and the parse error instead of guessing.

1. Validate the file with your editor or `jq`.
2. Fix the syntax error.
3. Re-run `amom install --dry-run`, then `amom install`.
4. If the client uses a format the installer does not support (for example a
   YAML Continue config), add the server manually using
   [INSTALL.md](INSTALL.md#manual-configuration).

JSONC comments are not preserved when the installer rewrites a config. A
one-time `.amom.bak` backup is created before the first write. The backup is not
updated on later runs; if it already exists, it may be older than the current
file.

## Restore an agent config from backup

```bash
ls ~/.config/opencode/opencode.json.amom.bak
cp ~/.config/opencode/opencode.json.amom.bak ~/.config/opencode/opencode.json
amom install --list
```

Adjust the path for the client. Backups are created next to the original file
with `.amom.bak` appended.

## A native install command failed

`amom install --native` tries the client's own CLI first and falls back to
merging the configuration file. The report includes a `native` note with the
failure reason. If the fallback also fails, use the manual configuration for
that client. The native path is optional; file merging is the deterministic
default.

## Continue does not see Amom

The installer writes Continue's JSON configuration at
`~/.continue/config.json` using
`experimental.modelContextProtocolServers`. Newer Continue releases may use
YAML. If your installation uses YAML, add the server manually or move the
setting to JSON. Also confirm MCP is enabled in Continue's agent mode; MCP tools
are not available in every chat mode.

## OpenCode does not see Amom

Current OpenCode uses `mcp.servers`. Older configurations may store servers
directly under `mcp`. The installer detects and preserves the legacy shape. If
neither shape is present, it writes `mcp.servers`. Check the file for:

```jsonc
{
  "mcp": {
    "servers": {
      "amom": {
        "type": "local",
        "command": ["/absolute/path/to/amom", "mcp"]
      }
    }
  }
}
```

Restart OpenCode or reload its MCP servers after editing.

## An index run is truncated

`truncated: true` means `--max-files` was reached. Amom stops scanning and does
not delete unseen files. Raise the limit deliberately for a monorepo:

```bash
amom index --max-files 150000 --max-file-bytes 2000000
```

A very large index increases disk use and first-search latency. Consider
narrowing the checkout or excluding generated trees in `.gitignore`.

## Memory problems

**A memory is wrong.** Use `amom update ID "corrected text"` or
`memory_update`. Do not save a second contradictory memory.

**A memory is duplicated.** Near-duplicates should merge automatically. If an
older duplicate remains, delete it with `amom forget ID`. Increase the
specificity of the content when saving.

**A memory is in the wrong scope.** Project memories require the project root;
global memories require `--global` / `global_scope: true`. Amom refuses
cross-scope edits rather than guessing.

**Too many stale notes.** Preview with `amom prune`, then apply deliberately:

```bash
amom prune --older-than-days 60
amom prune --older-than-days 60 --apply
```

**Memory search misses a fact.** Try a distinctive term from the stored text.
Retrieval is lexical. If the memory is important, update it with a clearer
statement rather than adding another copy.

## Reset a project index

Delete the indexed rows and reindex:

```bash
sqlite3 "$(amom doctor | jq -r '.database.path')" \
  "DELETE FROM projects WHERE root = '/absolute/path/to/checkout';"
amom init --root /absolute/path/to/checkout
```

Project deletion cascades to files, chunks, symbols, imports, relations, runs,
snapshots, and project memories. Global memories are not deleted. Stop agents
before doing this so they do not race the reset.

To reset everything, stop all clients, back up the database if needed, and
delete it:

```bash
rm ~/.local/share/amom/database/amom.sqlite3
```

The next command recreates an empty database. This also deletes every project
and every memory.

## Collect diagnostic information for a report

```bash
amom --version
python --version
amom doctor
amom install --list
```

Include the relevant error text and the client name. Remove absolute paths or
database contents that you do not want to share. Do not paste secrets, tokens,
or full memory contents into a public issue.

## Still stuck?

Open an issue at <https://github.com/asimawdah/amom/issues> with:

- the Amom and Python versions;
- operating system and client;
- the command or MCP tool call;
- the exact error;
- whether `amom doctor` passes.

See [SECURITY.md](SECURITY.md) for reporting vulnerabilities privately.
