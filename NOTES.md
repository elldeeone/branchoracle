# Brainstorm

## Decisions
- Telegram group is the interface for questions/answers.
- Bot should behave like Codex does locally: answer after deep repo inspection.
- Project name: BranchOracle
- Can run on a small always-on VM; local testing ok.
- Auto-respond in Telegram (no approval loop).
- Bot is just a conduit; Codex decides answer content/style.
- Queueing: single-file, one question at a time.
- Bot posts a “working on it” status before answering.
- No automatic citations; only if asked in the prompt.
- Integration approach: use Codex CLI logged into the VM.
- Bot is configured for a single repo and a specific branch.
- Bot responds only when tagged in a Telegram group.
- No wrapper prompt; raw questions piped to Codex.
- Keep a live Codex session for a few hours (context persists) before starting a new session.
- Repo/branch are set via bot config variables.
- Repo is assumed up to date; no auto checkout/pull.
- Single shared Codex session for the whole group (TTL a few hours).

## Constraints
- Must use existing Codex subscription/session (no API usage/cost).
- Read-only access to entire repo/branches; focus on current branch but may read master.
- No hard limits on question depth/scope.
- Access limited to a specific Telegram group (anyone in that group).

## Next steps
- Review `/Users/luke/Projects/codegen-tools/tools/codex-telegram-notify` for reuse.
