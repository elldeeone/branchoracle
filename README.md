# BranchOracle

Telegram group bot that forwards tagged questions to the Codex CLI for a single repo/branch.

## Setup
1. Install Codex CLI on the VM and log in.
2. Create a Telegram bot via BotFather and add it to your group.
3. Copy `.env.example` to `.env` and fill in the values.
4. Run the bot:

```bash
python3 branchoracle.py
```

## Get the group id
Message the bot once in the target group, then run:

```bash
curl -s "https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates"
```

Look for the `chat.id` value in the response.

## Behavior
- Responds only when tagged in the configured group (e.g. `@YourBot` in the message).
- Sends a "Working on it" status before answering.
- Uses a single queued question at a time (`data/queue.json`).
- Reuses a Codex session for a few hours (`CODEX_SESSION_TTL_HOURS`).
- No git checkout/pull is performed; the repo is assumed up to date.
