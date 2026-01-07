#!/usr/bin/env python3
from __future__ import annotations
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
def log(message: str) -> None:
    timestamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    print(f"[{timestamp}] {message}", file=sys.stderr)
def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        if raw.startswith("export "):
            raw = raw[len("export ") :].strip()
        if "=" not in raw:
            continue
        key, value = raw.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"").strip("'")
        if key:
            os.environ[key] = value
def parse_overrides(raw: str) -> list[str]:
    if not raw:
        return []
    parts = re.split(r"[;,]", raw)
    return [part.strip() for part in parts if part.strip()]
def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"Missing required env var: {name}")
    return value
def parse_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise SystemExit(f"Invalid integer for {name}: {raw}") from exc
def parse_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise SystemExit(f"Invalid number for {name}: {raw}") from exc
@dataclass
class Config:
    token: str
    group_id: int
    repo_dir: Path
    branch: str
    codex_path: str
    codex_model: str | None
    codex_overrides: list[str]
    codex_sandbox: str
    session_ttl_hours: float
    poll_timeout: int
    poll_interval: float
    data_dir: Path
def load_config() -> Config:
    load_env_file(Path(".env"))
    token = require_env("TELEGRAM_BOT_TOKEN")
    group_id = parse_int("TELEGRAM_GROUP_ID", 0)
    if group_id == 0:
        raise SystemExit("TELEGRAM_GROUP_ID must be set to the numeric group id")
    repo_dir = Path(require_env("BOT_REPO_DIR")).expanduser()
    branch = require_env("BOT_BRANCH")
    codex_path = os.environ.get("CODEX_PATH", "codex")
    codex_model = os.environ.get("CODEX_MODEL") or None
    codex_sandbox = os.environ.get("CODEX_SANDBOX", "read-only")
    codex_overrides = parse_overrides(os.environ.get("CODEX_CONFIG_OVERRIDES", ""))
    session_ttl_hours = parse_float("CODEX_SESSION_TTL_HOURS", 4.0)
    poll_timeout = parse_int("TELEGRAM_POLL_TIMEOUT", 30)
    poll_interval = parse_float("TELEGRAM_POLL_INTERVAL", 1.0)
    data_dir = Path(os.environ.get("BRANCHORACLE_DATA_DIR", "data"))
    return Config(
        token=token,
        group_id=group_id,
        repo_dir=repo_dir,
        branch=branch,
        codex_path=codex_path,
        codex_model=codex_model,
        codex_overrides=codex_overrides,
        codex_sandbox=codex_sandbox,
        session_ttl_hours=session_ttl_hours,
        poll_timeout=poll_timeout,
        poll_interval=poll_interval,
        data_dir=data_dir,
    )
def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        log(f"Failed to parse {path}, resetting.")
        return default
def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(data, indent=2, sort_keys=True))
    tmp_path.replace(path)
def telegram_request(config: Config, method: str, params: dict[str, Any]) -> Any:
    url = f"https://api.telegram.org/bot{config.token}/{method}"
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = json.loads(resp.read().decode())
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram error for {method}: {payload}")
    return payload["result"]
def telegram_get_me(config: Config) -> dict[str, Any]:
    return telegram_request(config, "getMe", {})
def telegram_get_updates(config: Config, offset: int) -> list[dict[str, Any]]:
    params = {
        "timeout": config.poll_timeout,
        "offset": offset,
        "allowed_updates": json.dumps(["message"]),
    }
    return telegram_request(config, "getUpdates", params)
def telegram_send_message(
    config: Config,
    chat_id: int,
    text: str,
    reply_to_message_id: int | None = None,
    message_thread_id: int | None = None,
) -> None:
    params: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    if reply_to_message_id is not None:
        params["reply_to_message_id"] = reply_to_message_id
    if message_thread_id is not None:
        params["message_thread_id"] = message_thread_id
    telegram_request(config, "sendMessage", params)
def remove_spans(text: str, spans: list[tuple[int, int]]) -> str:
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + text[end:]
    return text
def find_mention_spans(text: str, entities: list[dict[str, Any]], bot_username: str) -> list[tuple[int, int]]:
    if not text:
        return []
    mention_token = f"@{bot_username.lower()}"
    spans: list[tuple[int, int]] = []
    for entity in entities:
        entity_type = entity.get("type")
        if entity_type not in {"mention", "bot_command"}:
            continue
        offset = entity.get("offset")
        length = entity.get("length")
        if offset is None or length is None:
            continue
        snippet = text[offset : offset + length]
        if mention_token in snippet.lower():
            spans.append((offset, offset + length))
    if not spans:
        lowered = text.lower()
        idx = lowered.find(mention_token)
        if idx != -1:
            spans.append((idx, idx + len(mention_token)))
    return spans
def has_content_without_mentions(text: str, spans: list[tuple[int, int]], bot_username: str) -> bool:
    cleaned = remove_spans(text, spans)
    cleaned = re.sub(rf"@{re.escape(bot_username)}", "", cleaned, flags=re.IGNORECASE)
    return bool(cleaned.strip())
def extract_prompt(message: dict[str, Any], bot_username: str) -> str | None:
    text = message.get("text")
    if not text:
        return None
    entities = message.get("entities") or []
    spans = find_mention_spans(text, entities, bot_username)
    if not spans:
        return None
    if not has_content_without_mentions(text, spans, bot_username):
        return None
    return text
def clip(text: str, limit: int = 1800) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."
def split_for_telegram(text: str, limit: int = 3500) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    buffer = ""
    for para in text.split("\n\n"):
        candidate = f"{buffer}\n\n{para}" if buffer else para
        if len(candidate) <= limit:
            buffer = candidate
            continue
        if buffer:
            chunks.append(buffer)
            buffer = ""
        if len(para) <= limit:
            buffer = para
            continue
        start = 0
        while start < len(para):
            chunks.append(para[start : start + limit])
            start += limit
    if buffer:
        chunks.append(buffer)
    return chunks
def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None
def session_is_fresh(state: dict[str, Any], ttl_hours: float) -> bool:
    session_id = state.get("session_id")
    if not session_id:
        return False
    last_used = parse_iso(state.get("session_last_used_at"))
    if not last_used:
        return False
    return datetime.now(timezone.utc) - last_used < timedelta(hours=ttl_hours)
def find_uuid(value: Any) -> str | None:
    if isinstance(value, str) and UUID_RE.match(value):
        return value
    if isinstance(value, dict):
        for item in value.values():
            found = find_uuid(item)
            if found:
                return found
    if isinstance(value, list):
        for item in value:
            found = find_uuid(item)
            if found:
                return found
    return None
def extract_session_id(event: dict[str, Any]) -> str | None:
    for key in (
        "session_id",
        "sessionId",
        "conversation_id",
        "conversationId",
        "thread_id",
        "threadId",
    ):
        value = event.get(key)
        if isinstance(value, str) and UUID_RE.match(value):
            return value
    session = event.get("session")
    if isinstance(session, dict):
        value = session.get("id")
        if isinstance(value, str) and UUID_RE.match(value):
            return value
    if event.get("type") in {"session", "session_start", "session_started"}:
        found = find_uuid(event)
        if found:
            return found
    return None
def parse_codex_stdout(stdout: str) -> tuple[str | None, str | None]:
    session_id: str | None = None
    assistant_message: str | None = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if session_id is None:
            session_id = extract_session_id(event)
        if assistant_message is None:
            message = event.get("message")
            if isinstance(message, dict) and message.get("role") == "assistant":
                content = message.get("content")
                if isinstance(content, str):
                    assistant_message = content
            elif event.get("role") == "assistant" and isinstance(event.get("content"), str):
                assistant_message = event.get("content")
    return session_id, assistant_message
def build_codex_command(
    config: Config, prompt: str, session_id: str | None, output_file: Path
) -> list[str]:
    cmd = [
        config.codex_path,
        "exec",
        "--json",
        "--output-last-message",
        str(output_file),
        "--sandbox",
        config.codex_sandbox,
        "-C",
        str(config.repo_dir),
    ]
    if config.codex_model:
        cmd.extend(["-m", config.codex_model])
    for override in config.codex_overrides:
        cmd.extend(["-c", override])
    if session_id:
        cmd.extend(["resume", session_id, prompt])
    else:
        cmd.append(prompt)
    return cmd
def run_codex(
    config: Config, prompt: str, session_id: str | None, output_file: Path
) -> tuple[str | None, str | None, str | None]:
    cmd = build_codex_command(config, prompt, session_id, output_file)
    log(f"Running Codex: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    stdout = result.stdout or ""
    stderr = result.stderr or ""
    parsed_session_id, parsed_message = parse_codex_stdout(stdout)
    message: str | None = None
    if output_file.exists():
        try:
            message = output_file.read_text().strip()
        except OSError:
            message = None
    if not message:
        message = parsed_message
    if result.returncode != 0:
        error = stderr.strip() or stdout.strip() or "Codex failed with no output"
        return None, parsed_session_id, error
    return message, parsed_session_id, None
def verify_repo(config: Config) -> None:
    if not config.repo_dir.exists():
        raise SystemExit(f"Repo dir not found: {config.repo_dir}")
    if not (config.repo_dir / ".git").exists():
        log(f"Warning: {config.repo_dir} is not a git repo")
        return
    try:
        current = subprocess.check_output(
            ["git", "-C", str(config.repo_dir), "rev-parse", "--abbrev-ref", "HEAD"],
            text=True,
        ).strip()
        if current != config.branch:
            log(
                f"Warning: repo branch is {current}, expected {config.branch}. No checkout performed."
            )
    except subprocess.CalledProcessError:
        log("Warning: failed to read current git branch")
def main() -> None:
    config = load_config()
    verify_repo(config)
    config.data_dir.mkdir(parents=True, exist_ok=True)
    state_file = config.data_dir / "state.json"
    queue_file = config.data_dir / "queue.json"
    state = read_json(state_file, {"last_update_id": 0})
    queue: list[dict[str, Any]] = read_json(queue_file, [])
    me = telegram_get_me(config)
    bot_username = me.get("username")
    if not bot_username:
        raise SystemExit("Failed to resolve bot username from Telegram")
    log(f"BranchOracle online. bot=@{bot_username} group_id={config.group_id}")
    while True:
        if queue:
            item = queue.pop(0)
            write_json(queue_file, queue)
            chat_id = item["chat_id"]
            message_id = item["message_id"]
            thread_id = item.get("message_thread_id")
            try:
                telegram_send_message(
                    config,
                    chat_id,
                    "Working on it. I'll reply here.",
                    reply_to_message_id=message_id,
                    message_thread_id=thread_id,
                )
            except Exception as exc:
                log(f"Failed to send working status: {exc}")
            fresh_session = session_is_fresh(state, config.session_ttl_hours)
            active_session = state.get("session_id") if fresh_session else None
            output_file = config.data_dir / "last_message.txt"
            message, new_session_id, error = run_codex(
                config, item["text"], active_session, output_file
            )
            if new_session_id and new_session_id != state.get("session_id"):
                state["session_id"] = new_session_id
                state["session_started_at"] = datetime.now(timezone.utc).isoformat()
            state["session_last_used_at"] = datetime.now(timezone.utc).isoformat()
            write_json(state_file, state)
            if error:
                error_text = clip(error)
                try:
                    telegram_send_message(
                        config,
                        chat_id,
                        f"Codex error: {error_text}",
                        reply_to_message_id=message_id,
                        message_thread_id=thread_id,
                    )
                except Exception as exc:
                    log(f"Failed to send error message: {exc}")
                continue
            if not message:
                try:
                    telegram_send_message(
                        config,
                        chat_id,
                        "Codex returned no message.",
                        reply_to_message_id=message_id,
                        message_thread_id=thread_id,
                    )
                except Exception as exc:
                    log(f"Failed to send empty-message notice: {exc}")
                continue
            for chunk in split_for_telegram(message):
                try:
                    telegram_send_message(
                        config,
                        chat_id,
                        chunk,
                        reply_to_message_id=message_id,
                        message_thread_id=thread_id,
                    )
                except Exception as exc:
                    log(f"Failed to send response chunk: {exc}")
                    break
            continue
        try:
            updates = telegram_get_updates(config, int(state.get("last_update_id", 0)) + 1)
        except Exception as exc:
            log(f"Telegram getUpdates failed: {exc}")
            time.sleep(2)
            continue
        if not updates:
            time.sleep(config.poll_interval)
            continue
        for update in updates:
            update_id = update.get("update_id")
            if update_id is None:
                continue
            state["last_update_id"] = update_id
            message = update.get("message")
            if not message:
                continue
            if message.get("from", {}).get("is_bot"):
                continue
            chat = message.get("chat") or {}
            if chat.get("type") not in {"group", "supergroup"}:
                continue
            if chat.get("id") != config.group_id:
                continue
            prompt = extract_prompt(message, bot_username)
            if not prompt:
                continue
            queue.append(
                {
                    "update_id": update_id,
                    "chat_id": chat.get("id"),
                    "message_id": message.get("message_id"),
                    "message_thread_id": message.get("message_thread_id"),
                    "text": prompt,
                    "from": message.get("from"),
                    "received_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        write_json(queue_file, queue)
        write_json(state_file, state)
if __name__ == "__main__":
    main()
