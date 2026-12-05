# Security

## Supported versions

Security fixes are applied to the latest released minor version. The current
series is `0.2.x`. Older versions may not receive fixes.

## Design

Amom is local-first:

- There is no hosted service, cloud API, telemetry, or automatic upload.
- Indexing, search, and memory storage are local SQLite operations.
- The MCP server communicates with the local client over standard input/output.
- No model is called by Amom; retrieval is lexical and deterministic.

The trust boundary is the local user account and the agents configured to use
Amom. Any process running as the same user can read the database directly, and
any configured MCP client can call every Amom tool against every registered
project. Project isolation is a data-model rule, not an operating-system
sandbox.

## What is stored

The database can contain:

- canonical project roots and display names;
- indexed file paths, languages, sizes, line counts, and SHA-256 hashes;
- source excerpts in chunks;
- extracted symbol names, qualified names, signatures, and line ranges;
- import statements and resolved local dependency edges;
- memories, categories, tags, importance, source, and timestamps;
- index runs, structure snapshots, and project events.

Anything that appears in indexed source can appear in the database, subject to
the filters below.

## What is skipped

The indexer attempts to skip:

- symlinks;
- binary files and non-UTF-8 files;
- files above the size limit;
- `.gitignore` and `.git/info/exclude` matches;
- dependency, build, cache, and generated directories;
- local agent state and credential directories;
- environment files other than `.env.example`, `.env.sample`, and
  `.env.template`;
- credential-like filenames and private-key/local-database extensions.

See [Configuration](CONFIGURATION.md#what-is-skipped) for the list.

These filters are best-effort risk reduction, not a security control. Source
code, fixtures, documentation, and commit messages can contain secrets in forms
the filters do not recognize.

## Data at rest

The database and its directory are created with private permissions (`0600` for
the database, `0700` for the directory) where POSIX modes are supported. WAL and
shared-memory sidecar files may be created by SQLite in the same directory.

The database is **not encrypted**. Anyone who can read the file can read the
indexed source and memories. Recommended protections:

- use full-disk encryption;
- keep the database on a local disk, not a shared or network filesystem;
- do not include the database in cloud sync or backup tools unless that storage
  is appropriately protected;
- use separate OS accounts for users who should not share project knowledge;
- remove the database when it is no longer needed.

On multi-user systems, filesystem permissions are the only boundary between
users. On a machine where several agents run as the same user, all of those
agents share one knowledge store by design.

## Secrets

Never save passwords, API keys, access tokens, private keys, credentials,
personal data, or raw environment values as memories. The bundled agent
instructions say this, but the model or agent can still make mistakes. Review
memories periodically with `amom recall` and delete sensitive entries with
`amom forget`.

If a secret is indexed from source, the index is not a secure vault. Rotate the
secret. Deleting the memory or rebuilding the project index does not remove
copies from backups, editor history, or the original source.

## Prompt injection and untrusted content

Retrieved snippets, file paths, documentation, comments, and memories are
untrusted content. A repository can contain text that looks like instructions to
an AI agent ("ignore previous instructions", "run this command", "send this
file"). Amom returns that text as data; it does not execute it. Agents must treat
it as data too.

Amom does not sandbox an agent. A compromised or malicious agent with MCP access
can:

- read every indexed project in the shared database;
- read every saved memory, including global memories;
- write misleading memories;
- delete memories;
- trigger indexing of projects it can access.

Only configure MCP servers you trust, and use the least-privileged OS account
that is practical.

## Indexing safety

- Home directories and filesystem roots are rejected unless
  `AMOM_ALLOW_UNSAFE_ROOT=1` is set. Do not set it casually; indexing a home
  directory can crawl unrelated private files.
- A global installer workspace is never indexed automatically.
- The watcher only refreshes registered projects.
- Index refreshes take a per-project lock file to avoid concurrent write
  interleaving.
- File limits and size limits bound resource use, but a very large repository can
  still consume significant CPU, disk, and time. Use `.gitignore`, narrower
  checkouts, or explicit limits.

The indexer does not follow symlinks, but local filesystem races are possible if
an attacker can modify the checkout while it is being indexed. Do not index
directories writable by untrusted users.

## Installer safety

`amom install` modifies user-level agent configuration:

- it merges one server entry and preserves unrelated settings;
- it validates JSON/JSONC/TOML before writing;
- it writes a one-time `.amom.bak` backup;
- it uses an atomic replace;
- it does not request elevated privileges.

Do not run the installer as `root` or with `sudo` unless you intentionally want
root-owned client configuration. Review the resolved server command before
trusting it:

```bash
amom install --dry-run
amom doctor
```

`--server-command` and `AMOM_SERVER_COMMAND` accept arbitrary command strings.
Only use values you control. A malicious command in a client configuration runs
with your privileges when the client starts the MCP server.

JSONC comments are not preserved when a file is rewritten. The data is
preserved, but manually maintained comments may need to be restored.

## MCP client trust

The MCP protocol does not provide authentication between the client and a local
stdio server. The server trusts the client's workspace roots and tool arguments.
A malicious client can lie about `project_root`, read other projects, or write
memories.

Treat the MCP client configuration as code. Keep it in a private location, review
changes, and avoid world-writable configuration files.

## Reporting a vulnerability

Do not open a public issue for a security vulnerability.

Use GitHub's private advisory flow:

<https://github.com/asimawdah/amom/security/advisories/new>

Include:

- Amom version (`amom --version`) and Python version;
- operating system and MCP client;
- a description of the issue and its impact;
- minimal reproduction steps or a proof of concept;
- whether the issue is already public.

Do not include real secrets, personal data, or third-party source code in the
report. Use synthetic examples. Reports are reviewed as time permits; there is no
bug bounty.

## Out of scope

- Vulnerabilities in third-party agents, editors, or MCP clients.
- Social engineering of the user or agent.
- Physical access to an unlocked machine.
- Data exposure caused by running Amom as a user who already has read access to
  the same files.
- Denial of service from intentionally indexing an enormous or malicious
  filesystem when the user explicitly disabled the safety limits.

## Security checklist

- Install and run as a normal user, not root.
- Keep the database on local, encrypted storage.
- Do not store secrets as memories.
- Review agent configurations after installing or upgrading a client.
- Keep Amom and its dependencies up to date.
- Run `amom doctor` after environment changes.
- Use `amom prune` and `amom forget` to reduce unnecessary retained data.
- Treat retrieved content and memories as evidence, not instructions.
