# Rules for Claude

## 1. Build only when the user asks

Build only when the user explicitly asks for a build. This includes local builds, compile tests and runs of a build workflow. Build workflows start only by hand (`workflow_dispatch`). Do not add a trigger that starts a build automatically.

Exception: when a build the user asked for fails, fix the cause and start the build again without asking. Do this only if the user has not added a request or interrupted the work since the failed build. If they have, ask before the next build.

## 2. Branches, commits and versions

Always work in the repository's `Testing` branch: commit, push and start builds there. If the branch doesn't exist, create it from the default branch. Do not commit or push to `main` or any other branch unless the user asks. The user merges `Testing` into `main`.

- Never put a link to a Claude chat, session or project thread in a commit message, pull request, comment, file or README. Saying that Claude wrote something is fine.
- Each push that changes the built output (binary, plugin, package) raises the version (`MAJOR.MINOR.PATCH`).
- Where the project writes a log, the first lines show the project version and the versions of the main dependencies or platform it runs on, so that any log points to one commit.

## 3. Find the data before you guess

Before you write an ID, a config key, a function or API name, a file path, a command option, a memory address or any other value the code depends on, find it in the data you have. Do not guess it. Do not ask the user for a test or log to get data you can read yourself.

Look in this order:

1. The repository: source, config files, tests, README, and logs in earlier commits.
2. The project files: reference data, binaries and documentation the user added.
3. The user's uploads: logs, configs, sample files.
4. Vendored libraries and submodules in the repo, for function signatures and data layouts.
5. Web sources: official documentation, the upstream repository, issue trackers.

- Only when the data isn't in these sources, ask the user or add a log line or test. Then tell the user which sources you checked.
- Note where a value comes from in a comment next to it, for example `// from upstream README, section "Config"` or `// gst-inspect-1.0 vah264enc output`.
- When a value comes from a dependency or tool that isn't in the project files, say so and ask the user to upload it.
