"""Feishu (飞书) messaging adapter, message-redline validator, and conservative reply classifier.

Pure Python standard library (`urllib.request` + `json`). Never logs or persists
secrets in project repositories; resolves credentials from explicit path,
environment variables, or `~/.gemini/config/feishu.json`.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

__all__ = [
    "DEFAULT_DOMAIN",
    "MAX_LINES",
    "MAX_CHARS",
    "FeishuError",
    "FeishuConfigError",
    "FeishuMessageError",
    "FeishuConfig",
    "SentMessage",
    "IncomingMessage",
    "FeishuTransport",
    "OpenApiFeishuTransport",
    "MockFeishuTransport",
    "resolve_feishu_config_path",
    "load_feishu_config",
    "validate_beta_message",
    "format_beta_message",
    "classify_reply",
]

DEFAULT_DOMAIN = "https://open.feishu.cn"
MAX_LINES = 5
MAX_CHARS = 150

_STACKTRACE_MARKERS = (
    "Traceback (most recent call last):",
    "AssertionError:",
    "SyntaxError:",
    "ModuleNotFoundError:",
)

_OBJECTION_MARKERS = (
    "不",
    "别",
    "差",
    "但是",
    "不过",
    "除了",
    "问题",
    "建议",
    "改",
    "修",
    "bug",
    "but",
    "however",
    "except",
    "fix",
    "issue",
    "change",
    "wait",
    "?",
    "？",
)

_APPROVAL_EXACT = frozenset({
    "通过",
    "通过了",
    "过了",
    "ok",
    "lgtm",
    "approved",
    "approve",
    "pass",
    "passed",
    "没问题",
    "可以",
    "同意",
    "ship it",
    "looks good",
})


class FeishuError(Exception):
    """Base Feishu adapter error."""


class FeishuConfigError(FeishuError):
    """Missing or invalid Feishu configuration."""


class FeishuMessageError(FeishuError):
    """Outgoing beta message violates anti-bother redlines."""


@dataclass(frozen=True)
class FeishuConfig:
    app_id: str
    app_secret: str
    domain: str = DEFAULT_DOMAIN
    default_receive_id: str = ""
    default_receive_id_type: str = "open_id"
    default_p2p_chat_id: str = ""
    bot_open_id: str = ""


@dataclass(frozen=True)
class SentMessage:
    message_id: str
    chat_id: str
    create_time_ms: int
    receive_id: str
    receive_id_type: str


@dataclass(frozen=True)
class IncomingMessage:
    message_id: str
    chat_id: str
    sender_id: str
    sender_type: str
    text: str
    create_time_ms: int
    msg_type: str = "text"
    image_key: str = ""


class FeishuTransport(Protocol):
    def send_text(self, text: str, *, to: str | None = None, id_type: str | None = None) -> SentMessage:
        ...

    def fetch_replies(self, chat_id: str, *, since_ms: int = 0, limit: int = 20) -> list[IncomingMessage]:
        ...


def resolve_feishu_config_path(explicit: str | Path | None = None) -> Path:
    if explicit is not None:
        return Path(explicit)
    for env_key in ("SUPERDEV_FEISHU_CONFIG", "FEISHU_CONFIG"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return Path(val)
    return Path.home() / ".gemini" / "config" / "feishu.json"


def _infer_id_type(receive_id: str, explicit: str | None = None) -> str:
    if explicit:
        return explicit.strip()
    if receive_id.startswith("oc_"):
        return "chat_id"
    if receive_id.startswith("ou_"):
        return "open_id"
    return "open_id"


def load_feishu_config(config_path: str | Path | None = None) -> FeishuConfig:
    path = resolve_feishu_config_path(config_path)
    raw: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise FeishuConfigError(f"Feishu config must be a JSON object: {path}")
            raw = loaded
        except ValueError as e:
            raise FeishuConfigError(f"Invalid JSON in Feishu config {path}: {e}") from e

    app_id = os.environ.get("FEISHU_APP_ID", str(raw.get("app_id") or "")).strip()
    app_secret = os.environ.get("FEISHU_APP_SECRET", str(raw.get("app_secret") or "")).strip()
    domain = os.environ.get("FEISHU_DOMAIN", str(raw.get("domain") or DEFAULT_DOMAIN)).strip().rstrip("/")
    receive_id = os.environ.get(
        "FEISHU_DEFAULT_RECEIVE_ID", str(raw.get("default_receive_id") or "")
    ).strip()
    id_type = str(raw.get("default_receive_id_type") or "").strip() or _infer_id_type(receive_id)
    chat_id = os.environ.get(
        "FEISHU_DEFAULT_P2P_CHAT_ID", str(raw.get("default_p2p_chat_id") or "")
    ).strip()
    bot_open_id = str(raw.get("bot_open_id") or "").strip()

    if not app_id or not app_secret:
        raise FeishuConfigError(
            "Missing Feishu app_id or app_secret (configure ~/.gemini/config/feishu.json or env)"
        )
    return FeishuConfig(
        app_id=app_id,
        app_secret=app_secret,
        domain=domain or DEFAULT_DOMAIN,
        default_receive_id=receive_id,
        default_receive_id_type=id_type,
        default_p2p_chat_id=chat_id,
        bot_open_id=bot_open_id,
    )


def validate_beta_message(
    text: str, *, max_lines: int = MAX_LINES, max_chars: int = MAX_CHARS
) -> str:
    """Enforce Feishu zero-bother message redlines: non-empty, <=5 lines, <=150 chars, no stack traces."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise FeishuMessageError("Beta message cannot be empty")
    lines = cleaned.splitlines()
    if len(lines) > max_lines:
        raise FeishuMessageError(
            f"Beta message has {len(lines)} lines, exceeding limit of {max_lines} lines"
        )
    if len(cleaned) > max_chars:
        raise FeishuMessageError(
            f"Beta message length {len(cleaned)} exceeds limit of {max_chars} chars"
        )
    for marker in _STACKTRACE_MARKERS:
        if marker in cleaned:
            raise FeishuMessageError(f"Beta message must not contain debug stack trace ({marker})")
    return cleaned


def format_beta_message(
    version: str,
    summary: str,
    *,
    preview_url: str = "",
    reply_hint: str = "回复：通过 或直接发意见",
    brief_digest: str = "",
) -> str:
    """Format a concise beta release message guaranteed to fit <=5 lines and <=150 chars."""
    ver = (version or "beta").strip()
    hint = (reply_hint or "回复：通过 或直接发意见").strip()
    url_line = f"体验：{preview_url.strip()}" if preview_url.strip() else ""
    clean_digest = " ".join((brief_digest or "").split())
    digest_line = f"摘要：{clean_digest}" if clean_digest else ""
    prefix = f"【内测 {ver}】"
    static_overhead = len(prefix) + len(hint) + (len(url_line) + 1 if url_line else 0) + 1
    if digest_line:
        max_digest = max(8, MAX_CHARS - static_overhead - 10)
        if len(digest_line) > max_digest:
            digest_line = digest_line[: max(4, max_digest - 1)] + "…"
    fixed_len = static_overhead + (len(digest_line) + 1 if digest_line else 0)
    avail = max(8, MAX_CHARS - fixed_len)
    clean_sum = " ".join((summary or "请验收本次更新").split())
    if len(clean_sum) > avail:
        clean_sum = clean_sum[: max(1, avail - 1)] + "…"
    lines = [f"{prefix}{clean_sum}"]
    if digest_line:
        lines.append(digest_line)
    if url_line:
        lines.append(url_line)
    lines.append(hint)
    return validate_beta_message("\n".join(lines))


def classify_reply(text: str) -> str:
    """Conservatively classify human reply as 'approved' or 'feedback'."""
    raw = (text or "").strip()
    if not raw:
        return "feedback"
    lowered = raw.lower()
    # Ignore benign "没问题"/"没有问题" when scanning for the "问题" objection marker
    obj_scan = lowered.replace("没有问题", " ").replace("没问题", " ")
    if any(marker in obj_scan for marker in _OBJECTION_MARKERS):
        return "feedback"
    norm = re.sub(r"[\s。！!.,，~～]+", " ", lowered).strip()
    if norm in _APPROVAL_EXACT or norm.replace(" ", "") in _APPROVAL_EXACT:
        return "approved"
    parts = [p for p in norm.split() if p]
    if parts and all(p in _APPROVAL_EXACT for p in parts):
        return "approved"
    return "feedback"


def _http_json(
    method: str,
    url: str,
    *,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    body: bytes | None = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise FeishuError(f"Feishu HTTP {e.code} calling {url}: {err_body[:300]}") from e
    except urllib.error.URLError as e:
        raise FeishuError(f"Feishu network error calling {url}: {e.reason}") from e


def _parse_message_body(raw_content: str, msg_type: str) -> tuple[str, str]:
    """Return (readable_text, first_image_key) for text, post rich-text, and image messages."""
    if not raw_content:
        return "", ""
    try:
        parsed = json.loads(raw_content)
    except ValueError:
        return raw_content, ""
    if not isinstance(parsed, dict):
        return raw_content, ""
    if msg_type == "text":
        return str(parsed.get("text") or ""), ""
    if msg_type == "image":
        img_key = str(parsed.get("image_key") or "").strip()
        return (f"[image:{img_key}]" if img_key else "[image]"), img_key
    if msg_type == "post":
        parts: list[str] = []
        img_key = ""
        title = str(parsed.get("title") or "").strip()
        if title:
            parts.append(title)
        rows = parsed.get("content")
        if not isinstance(rows, list):
            for loc in parsed.values():
                if isinstance(loc, dict) and isinstance(loc.get("content"), list):
                    if not title and loc.get("title"):
                        parts.append(str(loc["title"]).strip())
                    rows = loc["content"]
                    break
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, list):
                    continue
                line_chunks: list[str] = []
                for node in row:
                    if not isinstance(node, dict):
                        continue
                    tag = str(node.get("tag") or "")
                    if tag in ("text", "a") and node.get("text"):
                        line_chunks.append(str(node["text"]))
                    elif tag == "img" and node.get("image_key"):
                        k = str(node["image_key"]).strip()
                        if not img_key:
                            img_key = k
                        line_chunks.append(f"[image:{k}]")
                if line_chunks:
                    parts.append("".join(line_chunks))
        return "\n".join(parts).strip(), img_key
    return json.dumps(parsed, ensure_ascii=False), ""


def _parse_text_body(raw_content: str, msg_type: str) -> str:
    text, _ = _parse_message_body(raw_content, msg_type)
    return text


class OpenApiFeishuTransport:
    """Real Feishu Open API transport using stdlib urllib."""

    def __init__(self, config: FeishuConfig):
        self.config = config

    def _tenant_token(self) -> str:
        url = f"{self.config.domain}/open-apis/auth/v3/tenant_access_token/internal"
        res = _http_json(
            "POST",
            url,
            payload={"app_id": self.config.app_id, "app_secret": self.config.app_secret},
        )
        if res.get("code", 0) != 0 or not res.get("tenant_access_token"):
            raise FeishuError(f"Failed to obtain Feishu tenant_access_token: code={res.get('code')}")
        return str(res["tenant_access_token"])

    def diagnose(self) -> dict[str, Any]:
        """Read-only bot connectivity check (never sends messages or exposes secrets)."""
        token = self._tenant_token()
        url = f"{self.config.domain}/open-apis/bot/v3/info"
        res = _http_json("GET", url, token=token)
        if res.get("code", 0) != 0:
            raise FeishuError(f"Feishu bot/v3/info error: {res.get('msg') or res.get('code')}")
        bot = res.get("bot") or {}
        return {
            "ok": True,
            "domain": self.config.domain,
            "app_name": str(bot.get("app_name") or ""),
            "open_id": str(bot.get("open_id") or self.config.bot_open_id),
            "activate_status": bot.get("activate_status"),
            "has_default_recipient": bool(self.config.default_receive_id),
        }

    def send_text(
        self, text: str, *, to: str | None = None, id_type: str | None = None
    ) -> SentMessage:
        cleaned = validate_beta_message(text)
        receive_id = (to or self.config.default_receive_id).strip()
        if not receive_id:
            raise FeishuConfigError("No recipient specified and default_receive_id is empty")
        receive_id_type = _infer_id_type(receive_id, id_type or self.config.default_receive_id_type)
        token = self._tenant_token()
        qs = urllib.parse.urlencode({"receive_id_type": receive_id_type})
        url = f"{self.config.domain}/open-apis/im/v1/messages?{qs}"
        res = _http_json(
            "POST",
            url,
            token=token,
            payload={
                "receive_id": receive_id,
                "msg_type": "text",
                "content": json.dumps({"text": cleaned}, ensure_ascii=False),
            },
        )
        if res.get("code", 0) != 0:
            raise FeishuError(f"Feishu send failed: {res.get('msg') or res.get('code')}")
        data = res.get("data") or {}
        ct_raw = str(data.get("create_time") or "0")
        return SentMessage(
            message_id=str(data.get("message_id") or ""),
            chat_id=str(data.get("chat_id") or self.config.default_p2p_chat_id or ""),
            create_time_ms=int(ct_raw) if ct_raw.isdigit() else 0,
            receive_id=receive_id,
            receive_id_type=receive_id_type,
        )

    def fetch_replies(
        self, chat_id: str, *, since_ms: int = 0, limit: int = 20
    ) -> list[IncomingMessage]:
        target_chat = (chat_id or self.config.default_p2p_chat_id).strip()
        if not target_chat:
            raise FeishuConfigError("No chat_id available to poll Feishu replies")
        token = self._tenant_token()
        qs = urllib.parse.urlencode({
            "container_id_type": "chat",
            "container_id": target_chat,
            "sort_type": "ByCreateTimeDesc",
            "page_size": max(1, min(limit, 50)),
        })
        url = f"{self.config.domain}/open-apis/im/v1/messages?{qs}"
        res = _http_json("GET", url, token=token)
        if res.get("code", 0) != 0:
            raise FeishuError(f"Feishu history failed: {res.get('msg') or res.get('code')}")
        items = (res.get("data") or {}).get("items") or []
        out: list[IncomingMessage] = []
        for it in items:
            if it.get("deleted"):
                continue
            sender = it.get("sender") or {}
            sender_type = str(sender.get("sender_type") or "")
            sender_id = str(sender.get("id") or "")
            if sender_type != "user":
                continue
            if self.config.bot_open_id and sender_id == self.config.bot_open_id:
                continue
            ct_raw = str(it.get("create_time") or "0")
            ct_ms = int(ct_raw) if ct_raw.isdigit() else 0
            if ct_ms < since_ms:
                continue
            body = it.get("body") or {}
            mtype = str(it.get("msg_type") or "text")
            msg_text, img_key = _parse_message_body(str(body.get("content") or ""), mtype)
            out.append(
                IncomingMessage(
                    message_id=str(it.get("message_id") or ""),
                    chat_id=target_chat,
                    sender_id=sender_id,
                    sender_type=sender_type,
                    text=msg_text.strip(),
                    create_time_ms=ct_ms,
                    msg_type=mtype,
                    image_key=img_key,
                )
            )
        out.sort(key=lambda m: m.create_time_ms)
        return out

    def fetch_history(
        self, chat_id: str = "", *, limit: int = 10
    ) -> list[IncomingMessage]:
        """Fetch recent non-deleted messages (both user and bot, including image/post)."""
        target_chat = (chat_id or self.config.default_p2p_chat_id).strip()
        if not target_chat:
            raise FeishuConfigError("No chat_id available to read Feishu history")
        token = self._tenant_token()
        qs = urllib.parse.urlencode({
            "container_id_type": "chat",
            "container_id": target_chat,
            "sort_type": "ByCreateTimeDesc",
            "page_size": max(1, min(limit, 50)),
        })
        url = f"{self.config.domain}/open-apis/im/v1/messages?{qs}"
        res = _http_json("GET", url, token=token)
        if res.get("code", 0) != 0:
            raise FeishuError(f"Feishu history failed: {res.get('msg') or res.get('code')}")
        items = (res.get("data") or {}).get("items") or []
        out: list[IncomingMessage] = []
        for it in items:
            if it.get("deleted"):
                continue
            sender = it.get("sender") or {}
            ct_raw = str(it.get("create_time") or "0")
            ct_ms = int(ct_raw) if ct_raw.isdigit() else 0
            body = it.get("body") or {}
            mtype = str(it.get("msg_type") or "text")
            msg_text, img_key = _parse_message_body(str(body.get("content") or ""), mtype)
            out.append(
                IncomingMessage(
                    message_id=str(it.get("message_id") or ""),
                    chat_id=target_chat,
                    sender_id=str(sender.get("id") or ""),
                    sender_type=str(sender.get("sender_type") or ""),
                    text=msg_text.strip(),
                    create_time_ms=ct_ms,
                    msg_type=mtype,
                    image_key=img_key,
                )
            )
        out.sort(key=lambda m: m.create_time_ms)
        return out

    def download_resource(
        self,
        message_id: str,
        file_key: str,
        out_path: str | Path,
        *,
        resource_type: str = "image",
        timeout: float = 30.0,
    ) -> Path:
        """Download an image or file attachment from a Feishu message using stdlib urllib."""
        mid = (message_id or "").strip()
        fkey = (file_key or "").strip()
        if not mid or not fkey:
            raise FeishuError("message_id and file_key are required to download Feishu media")
        rtype = "file" if str(resource_type).strip().lower() == "file" else "image"
        token = self._tenant_token()
        qs = urllib.parse.urlencode({"type": rtype})
        url = (
            f"{self.config.domain}/open-apis/im/v1/messages/"
            f"{urllib.parse.quote(mid, safe='')}/resources/{urllib.parse.quote(fkey, safe='')}?{qs}"
        )
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            raise FeishuError(f"Feishu media HTTP {e.code} calling {url}: {err_body[:300]}") from e
        except urllib.error.URLError as e:
            raise FeishuError(f"Feishu media network error calling {url}: {e.reason}") from e
        if not data:
            raise FeishuError(f"Empty media response for message_id={mid} file_key={fkey}")
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return dest


class MockFeishuTransport:
    """In-memory Feishu transport for deterministic offline tests and lifecycle demos."""

    def __init__(self, chat_id: str = "oc_mock_p2p", initial_ms: int = 1_700_000_000_000):
        self.chat_id = chat_id
        self._clock = initial_ms
        self.sent: list[dict[str, Any]] = []
        self._incoming: list[IncomingMessage] = []

    def queue_reply(self, text: str, *, sender_id: str = "ou_human", msg_id: str | None = None) -> IncomingMessage:
        self._clock += 1000
        msg = IncomingMessage(
            message_id=msg_id or f"om_mock_in_{len(self._incoming) + 1}",
            chat_id=self.chat_id,
            sender_id=sender_id,
            sender_type="user",
            text=text,
            create_time_ms=self._clock,
        )
        self._incoming.append(msg)
        return msg

    def send_text(
        self, text: str, *, to: str | None = None, id_type: str | None = None
    ) -> SentMessage:
        cleaned = validate_beta_message(text)
        self._clock += 100
        mid = f"om_mock_out_{len(self.sent) + 1}"
        rec = SentMessage(
            message_id=mid,
            chat_id=self.chat_id,
            create_time_ms=self._clock,
            receive_id=to or "ou_default",
            receive_id_type=id_type or "open_id",
        )
        self.sent.append({"text": cleaned, "message_id": mid, "create_time_ms": self._clock})
        return rec

    def fetch_replies(
        self, chat_id: str, *, since_ms: int = 0, limit: int = 20
    ) -> list[IncomingMessage]:
        matched = [
            m for m in self._incoming
            if (not chat_id or m.chat_id == chat_id) and m.create_time_ms >= since_ms
        ]
        return matched[:limit]
