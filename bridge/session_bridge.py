#!/usr/bin/env python3
"""
Self-contained Python 3 stdlib bridge for Claudistill.

Combines local session metadata from Claude Code Desktop
(~/Library/Application Support/Claude/claude-code-sessions/) with transcript
JSONLs (~/.claude/projects/) and exports clean transcripts and structure maps.
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


APP_SUPPORT_CLAUDE = Path.home() / "Library" / "Application Support" / "Claude"
CLAUDE_CODE_SESSIONS_DIR = APP_SUPPORT_CLAUDE / "claude-code-sessions"
LOCAL_AGENT_SESSIONS_DIR = APP_SUPPORT_CLAUDE / "local-agent-mode-sessions"
CLAUDE_PROJECTS_DIR = Path.home() / ".claude" / "projects"
CACHE_DIR = Path.home() / "Library" / "Caches" / "io.github.jpress05.Claudistill"
INDEX_CACHE_VERSION = 2
INDEX_CACHE_PATH = CACHE_DIR / f"index_cache_v{INDEX_CACHE_VERSION}.json"

SCRATCH_KEY = "__scratch__"
SCRATCH_NAME = "Scratch / No Project"
INVALID_FILENAME_CHARS = re.compile(r'[/:\x00-\x1f<>\\|?*"]+')
MULTISPACE_RE = re.compile(r"\s+")
XML_TAG_RE = re.compile(r"<[^>]+>")


def _extract_text_content(content: Any, detailed: bool = False) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        text_parts: List[str] = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") == "text":
                    text_parts.append(item.get("text", ""))
                elif detailed and item.get("type") == "tool_use":
                    tool_name = item.get("name", "unknown")
                    tool_input = item.get("input", {})
                    text_parts.append(f"\n🔧 Using tool: {tool_name}")
                    text_parts.append(f"Input: {json.dumps(tool_input, indent=2)}\n")
        return "\n".join(text_parts)
    return str(content)


def _human_queued_command_attachment(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if entry.get("type") != "attachment":
        return None
    att = entry.get("attachment")
    if not isinstance(att, dict) or att.get("type") != "queued_command":
        return None
    origin = att.get("origin")
    if not isinstance(origin, dict) or origin.get("kind") != "human":
        return None
    return att


def extract_conversation(jsonl_path: Path, detailed: bool = False) -> List[Dict[str, str]]:
    conversation: List[Dict[str, str]] = []
    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            try:
                entry = json.loads(line.strip())
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            try:
                etype = entry.get("type")
                if etype == "user" and "message" in entry:
                    msg = entry["message"]
                    if isinstance(msg, dict) and msg.get("role") == "user":
                        text = _extract_text_content(msg.get("content", ""))
                        if text and text.strip():
                            conversation.append(
                                {
                                    "role": "user",
                                    "content": text,
                                    "timestamp": entry.get("timestamp", ""),
                                }
                            )
                elif etype == "assistant" and "message" in entry:
                    msg = entry["message"]
                    if isinstance(msg, dict) and msg.get("role") == "assistant":
                        text = _extract_text_content(msg.get("content", []), detailed=detailed)
                        if text and text.strip():
                            conversation.append(
                                {
                                    "role": "assistant",
                                    "content": text,
                                    "timestamp": entry.get("timestamp", ""),
                                }
                            )
                elif etype == "attachment":
                    att = _human_queued_command_attachment(entry)
                    if att is not None:
                        prompt = att.get("prompt")
                        if isinstance(prompt, (str, list)):
                            text = _extract_text_content(prompt)
                            if text and text.strip():
                                ts = entry.get("timestamp") or att.get("timestamp") or ""
                                conversation.append(
                                    {
                                        "role": "user",
                                        "content": text,
                                        "timestamp": ts if isinstance(ts, str) else "",
                                    }
                                )
                elif detailed:
                    if etype == "tool_use":
                        tool_data = entry.get("tool", {})
                        tool_name = tool_data.get("name", "unknown")
                        tool_input = tool_data.get("input", {})
                        conversation.append(
                            {
                                "role": "tool_use",
                                "content": f"🔧 Tool: {tool_name}\nInput: {json.dumps(tool_input, indent=2)}",
                                "timestamp": entry.get("timestamp", ""),
                            }
                        )
                    elif etype == "tool_result":
                        result = entry.get("result", {})
                        output = result.get("output", "") or result.get("error", "")
                        conversation.append(
                            {
                                "role": "tool_result",
                                "content": f"📤 Result:\n{output}",
                                "timestamp": entry.get("timestamp", ""),
                            }
                        )
                    elif etype == "system" and "message" in entry:
                        msg = entry.get("message", "")
                        if msg:
                            conversation.append(
                                {
                                    "role": "system",
                                    "content": f"ℹ️ System: {msg}",
                                    "timestamp": entry.get("timestamp", ""),
                                }
                            )
            except Exception:
                continue
    return conversation


def load_cache() -> Dict[str, Dict[str, Any]]:
    try:
        if INDEX_CACHE_PATH.exists():
            data = json.loads(INDEX_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_cache(cache: Dict[str, Dict[str, Any]]) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = INDEX_CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache), encoding="utf-8")
        tmp.replace(INDEX_CACHE_PATH)
    except Exception:
        pass


def fast_jsonl_stats(jsonl_path: Path, cache: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    stat = jsonl_path.stat()
    key = str(jsonl_path)
    cached = cache.get(key)
    if (
        cached
        and cached.get("cacheVersion") == INDEX_CACHE_VERSION
        and cached.get("mtime_ns") == stat.st_mtime_ns
        and cached.get("size") == stat.st_size
    ):
        return cached

    user_count = 0
    assistant_count = 0
    first_ts: Optional[float] = None
    last_ts: Optional[float] = None
    cwd: Optional[str] = None
    jsonl_title: Optional[str] = None
    first_user_preview: Optional[str] = None

    try:
        with open(jsonl_path, "rb") as f:
            for raw in f:
                # Fast-path binary checks avoid decoding huge non-message records (api blobs, attachments)
                is_user = b'"type":"user"' in raw or b'"type": "user"' in raw
                is_asst = b'"type":"assistant"' in raw or b'"type": "assistant"' in raw
                is_queued_cmd = b'"queued_command"' in raw
                is_title = (
                    b'"type":"custom-title"' in raw
                    or b'"type": "custom-title"' in raw
                    or b'"type":"ai-title"' in raw
                    or b'"type": "ai-title"' in raw
                )
                need_cwd = cwd is None and b'"cwd"' in raw

                if not (is_user or is_asst or is_queued_cmd or is_title or need_cwd):
                    continue

                try:
                    entry = json.loads(raw)
                except Exception:
                    continue

                if not isinstance(entry, dict):
                    continue

                etype = entry.get("type")
                if cwd is None and isinstance(entry.get("cwd"), str) and entry["cwd"]:
                    cwd = entry["cwd"]

                if etype == "custom-title" and isinstance(entry.get("customTitle"), str):
                    t = entry["customTitle"].strip()
                    if t:
                        jsonl_title = t
                elif etype == "ai-title" and not jsonl_title and isinstance(entry.get("aiTitle"), str):
                    t = entry["aiTitle"].strip()
                    if t:
                        jsonl_title = t

                if etype in ("user", "assistant"):
                    msg = entry.get("message")
                    if isinstance(msg, dict):
                        role = msg.get("role")
                        if etype == "user" and role == "user":
                            # Count only user messages that contain actual text (skip pure tool_result wrappers)
                            content = msg.get("content", "")
                            text = _extract_plain_text(content)
                            if text:
                                user_count += 1
                                if first_user_preview is None:
                                    cleaned = _clean_preview(text)
                                    if cleaned:
                                        first_user_preview = cleaned
                        elif etype == "assistant" and role == "assistant":
                            content = msg.get("content", "")
                            text = _extract_plain_text(content)
                            if text:
                                assistant_count += 1

                    ts_str = entry.get("timestamp")
                    if isinstance(ts_str, str) and ts_str:
                        ts = _parse_iso_ts(ts_str)
                        if ts is not None:
                            if first_ts is None or ts < first_ts:
                                first_ts = ts
                            if last_ts is None or ts > last_ts:
                                last_ts = ts
                elif etype == "attachment":
                    att = _human_queued_command_attachment(entry)
                    if att is not None:
                        prompt = att.get("prompt")
                        if isinstance(prompt, (str, list)):
                            text = _extract_plain_text(prompt)
                            if text:
                                user_count += 1
                                if first_user_preview is None:
                                    cleaned = _clean_preview(text)
                                    if cleaned:
                                        first_user_preview = cleaned
                                ts_str = entry.get("timestamp") or att.get("timestamp")
                                if isinstance(ts_str, str) and ts_str:
                                    ts = _parse_iso_ts(ts_str)
                                    if ts is not None:
                                        if first_ts is None or ts < first_ts:
                                            first_ts = ts
                                        if last_ts is None or ts > last_ts:
                                            last_ts = ts
    except Exception:
        pass

    result = {
        "cacheVersion": INDEX_CACHE_VERSION,
        "mtime_ns": stat.st_mtime_ns,
        "size": stat.st_size,
        "userCount": user_count,
        "assistantCount": assistant_count,
        "messageCount": user_count + assistant_count,
        "firstTs": first_ts,
        "lastTs": last_ts,
        "cwd": cwd,
        "jsonlTitle": jsonl_title,
        "firstUserPreview": first_user_preview,
    }
    cache[key] = result
    return result


def _extract_plain_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                t = item.get("text", "")
                if isinstance(t, str) and t.strip():
                    parts.append(t.strip())
        return "\n".join(parts)
    return ""


def _clean_preview(text: str) -> Optional[str]:
    t = XML_TAG_RE.sub("", text).strip()
    if not t:
        return None
    if t.startswith("tool_use_id") or "[Request interrupted" in t:
        return None
    if "session is being continued" in t.lower():
        return None
    t = MULTISPACE_RE.sub(" ", t).strip()
    if len(t) < 2:
        return None
    return t[:100]


def _parse_iso_ts(ts_str: str) -> Optional[float]:
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        return dt.timestamp()
    except Exception:
        return None


def _ms_to_sec(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)) and val > 0:
        return float(val) / 1000.0 if val > 1e11 else float(val)
    return None


def _is_scratch_cwd(cwd: str) -> bool:
    return "/Claude/scratch-workspaces/" in cwd or "scratch-workspaces" in cwd


def _decode_project_dir_name(dir_name: str) -> str:
    if dir_name.startswith("-Users-"):
        parts = dir_name.strip("-").split("-")
        if len(parts) >= 3:
            return "~/" + "/".join(parts[2:])
    return dir_name.lstrip("-")


def _normalize_project(cwd: Optional[str], fallback_dir_name: Optional[str]) -> Tuple[str, str, str, bool]:
    if cwd and cwd.strip():
        clean = cwd.rstrip("/")
        if _is_scratch_cwd(clean):
            return SCRATCH_KEY, SCRATCH_NAME, clean, True
        name = Path(clean).name or clean
        return clean, name, clean, False
    if fallback_dir_name:
        if "scratch-workspaces" in fallback_dir_name:
            return SCRATCH_KEY, SCRATCH_NAME, fallback_dir_name, True
        decoded = _decode_project_dir_name(fallback_dir_name)
        name = Path(decoded).name or decoded
        return decoded, name, decoded, False
    return SCRATCH_KEY, SCRATCH_NAME, "", True


def _read_custom_title_file(jsonl_path: Path) -> Optional[str]:
    ct_path = jsonl_path.parent / jsonl_path.stem / "custom-title.json"
    if not ct_path.exists():
        return None
    try:
        data = json.loads(ct_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            t = data.get("customTitle")
            if isinstance(t, str) and t.strip():
                return t.strip()
    except Exception:
        pass
    return None


def discover_sessions() -> Dict[str, Any]:
    cache = load_cache()
    cache_dirty = False

    # Excludes nested subagents/*.jsonl transcripts.
    top_jsonls_by_stem: Dict[str, Path] = {}
    if CLAUDE_PROJECTS_DIR.exists():
        for proj_dir in CLAUDE_PROJECTS_DIR.iterdir():
            if not proj_dir.is_dir():
                continue
            for item in proj_dir.iterdir():
                if item.is_file() and item.suffix == ".jsonl":
                    top_jsonls_by_stem[item.stem] = item

    sessions: List[Dict[str, Any]] = []
    claimed_stems: set[str] = set()
    by_session_id: Dict[str, Dict[str, Any]] = {}

    if CLAUDE_CODE_SESSIONS_DIR.exists():
        for meta_file in CLAUDE_CODE_SESSIONS_DIR.rglob("local_*.json"):
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(meta, dict):
                continue

            session_id = meta.get("sessionId")
            cli_id = meta.get("cliSessionId")
            if not isinstance(session_id, str):
                continue

            jsonl_path: Optional[Path] = None
            candidate_ids: List[str] = []
            if isinstance(cli_id, str) and cli_id:
                candidate_ids.append(cli_id)
            if session_id.startswith("local_"):
                candidate_ids.append(session_id[len("local_"):])
            for pid in meta.get("priorCliSessionIds") or []:
                if isinstance(pid, str):
                    candidate_ids.append(pid)

            matched_stem: Optional[str] = None
            for cid in candidate_ids:
                if cid in top_jsonls_by_stem:
                    jsonl_path = top_jsonls_by_stem[cid]
                    matched_stem = cid
                    break

            if jsonl_path is None or matched_stem is None:
                continue

            claimed_stems.add(matched_stem)
            for cid in candidate_ids:
                if cid in top_jsonls_by_stem:
                    claimed_stems.add(cid)

            prev_cached = cache.get(str(jsonl_path))
            stats = fast_jsonl_stats(jsonl_path, cache)
            if prev_cached is not stats:
                cache_dirty = True

            spawned_from = meta.get("spawnedFrom")
            session_kind = "main"
            parent_id: Optional[str] = None

            if isinstance(spawned_from, dict) and spawned_from.get("sideSession"):
                if spawned_from.get("btw"):
                    session_kind = "btw"
                else:
                    session_kind = "side_task"
                if isinstance(spawned_from.get("sessionId"), str):
                    parent_id = spawned_from["sessionId"]

            if isinstance(meta.get("displayParentSessionId"), str) and meta["displayParentSessionId"]:
                parent_id = meta["displayParentSessionId"]
            elif not parent_id and isinstance(meta.get("forkedFromSessionId"), str) and meta["forkedFromSessionId"]:
                parent_id = meta["forkedFromSessionId"]

            raw_cwd = meta.get("cwd") or meta.get("originCwd") or stats.get("cwd")
            proj_key, proj_name, proj_path, is_scratch = _normalize_project(
                raw_cwd, jsonl_path.parent.name
            )

            title = (meta.get("title") or "").strip()
            if not title:
                title = (
                    _read_custom_title_file(jsonl_path)
                    or stats.get("jsonlTitle")
                    or stats.get("firstUserPreview")
                    or f"Session {matched_stem[:8]}"
                )

            created_at = (
                _ms_to_sec(meta.get("createdAt"))
                or stats.get("firstTs")
                or jsonl_path.stat().st_mtime
            )
            last_activity_at = (
                _ms_to_sec(meta.get("lastActivityAt"))
                or stats.get("lastTs")
                or jsonl_path.stat().st_mtime
            )

            rec = {
                "id": session_id,
                "cliSessionId": matched_stem,
                "title": title,
                "projectKey": proj_key,
                "projectName": proj_name,
                "projectPath": proj_path,
                "isScratch": is_scratch,
                "createdAt": created_at,
                "lastActivityAt": last_activity_at,
                "sessionKind": session_kind,
                "isSideSession": session_kind != "main",
                "parentSessionId": parent_id,
                "parentTitle": None,
                "isArchived": bool(meta.get("isArchived", False)),
                "isStarred": bool(meta.get("isStarred", False)),
                "source": "desktop",
                "model": meta.get("model") if isinstance(meta.get("model"), str) else None,
                "jsonlPath": str(jsonl_path),
                "fileSizeBytes": stats["size"],
                "messageCount": stats["messageCount"],
                "userCount": stats["userCount"],
                "assistantCount": stats["assistantCount"],
                "preview": stats.get("firstUserPreview") or "",
            }
            sessions.append(rec)
            by_session_id[session_id] = rec

    if LOCAL_AGENT_SESSIONS_DIR.exists():
        for meta_file in LOCAL_AGENT_SESSIONS_DIR.rglob("local_*.json"):
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(meta, dict):
                continue
            session_id = meta.get("sessionId") or meta_file.stem
            if session_id in by_session_id:
                continue

            sibling_dir = meta_file.with_suffix("")
            jsonl_path = None
            if sibling_dir.is_dir():
                for cand in sorted(sibling_dir.rglob("*.jsonl")):
                    if cand.name != "audit.jsonl":
                        jsonl_path = cand
                        break
                if jsonl_path is None:
                    audit = sibling_dir / "audit.jsonl"
                    if audit.exists():
                        jsonl_path = audit

            if jsonl_path is None:
                continue

            prev_cached = cache.get(str(jsonl_path))
            stats = fast_jsonl_stats(jsonl_path, cache)
            if prev_cached is not stats:
                cache_dirty = True
            if stats["messageCount"] == 0:
                continue

            title = (meta.get("title") or "").strip() or stats.get("firstUserPreview") or "Local Agent Session"
            created_at = _ms_to_sec(meta.get("createdAt")) or stats.get("firstTs") or jsonl_path.stat().st_mtime
            last_activity_at = _ms_to_sec(meta.get("lastActivityAt")) or stats.get("lastTs") or jsonl_path.stat().st_mtime

            rec = {
                "id": f"cowork_{session_id}",
                "cliSessionId": meta.get("cliSessionId") or session_id,
                "title": title,
                "projectKey": "__cowork__",
                "projectName": "Local Agent / Cowork",
                "projectPath": str(sibling_dir),
                "isScratch": False,
                "createdAt": created_at,
                "lastActivityAt": last_activity_at,
                "sessionKind": "main",
                "isSideSession": False,
                "parentSessionId": None,
                "parentTitle": None,
                "isArchived": bool(meta.get("isArchived", False)),
                "isStarred": False,
                "source": "cowork",
                "model": meta.get("model") if isinstance(meta.get("model"), str) else None,
                "jsonlPath": str(jsonl_path),
                "fileSizeBytes": stats["size"],
                "messageCount": stats["messageCount"],
                "userCount": stats["userCount"],
                "assistantCount": stats["assistantCount"],
                "preview": stats.get("firstUserPreview") or "",
            }
            sessions.append(rec)
            by_session_id[rec["id"]] = rec

    for stem, jsonl_path in top_jsonls_by_stem.items():
        if stem in claimed_stems:
            continue
        prev_cached = cache.get(str(jsonl_path))
        stats = fast_jsonl_stats(jsonl_path, cache)
        if prev_cached is not stats:
            cache_dirty = True
        if stats["messageCount"] == 0:
            continue

        proj_key, proj_name, proj_path, is_scratch = _normalize_project(
            stats.get("cwd"), jsonl_path.parent.name
        )
        title = (
            _read_custom_title_file(jsonl_path)
            or stats.get("jsonlTitle")
            or stats.get("firstUserPreview")
            or f"CLI Session {stem[:8]}"
        )
        created_at = stats.get("firstTs") or jsonl_path.stat().st_mtime
        last_activity_at = stats.get("lastTs") or jsonl_path.stat().st_mtime

        rec = {
            "id": f"cli_{stem}",
            "cliSessionId": stem,
            "title": title,
            "projectKey": proj_key,
            "projectName": proj_name,
            "projectPath": proj_path,
            "isScratch": is_scratch,
            "createdAt": created_at,
            "lastActivityAt": last_activity_at,
            "sessionKind": "main",
            "isSideSession": False,
            "parentSessionId": None,
            "parentTitle": None,
            "isArchived": False,
            "isStarred": False,
            "source": "cli",
            "model": None,
            "jsonlPath": str(jsonl_path),
            "fileSizeBytes": stats["size"],
            "messageCount": stats["messageCount"],
            "userCount": stats["userCount"],
            "assistantCount": stats["assistantCount"],
            "preview": stats.get("firstUserPreview") or "",
        }
        sessions.append(rec)
        by_session_id[rec["id"]] = rec

    for s in sessions:
        pid = s.get("parentSessionId")
        if pid and pid in by_session_id:
            s["parentTitle"] = by_session_id[pid]["title"]

    name_to_keys: Dict[str, set[str]] = {}
    for s in sessions:
        name_to_keys.setdefault(s["projectName"], set()).add(s["projectKey"])
    for s in sessions:
        if len(name_to_keys.get(s["projectName"], set())) > 1 and not s["isScratch"] and s["projectPath"]:
            p = Path(s["projectPath"])
            if p.parent.name:
                s["projectName"] = f"{p.parent.name}/{p.name}"

    if cache_dirty:
        save_cache(cache)

    sessions.sort(key=lambda x: x["lastActivityAt"], reverse=True)

    return {
        "sessions": sessions,
        "count": len(sessions),
        "generatedAt": datetime.now().timestamp(),
    }


def preview_session(jsonl_path: Path, detailed: bool = False) -> Dict[str, Any]:
    if not jsonl_path.exists():
        return {"error": f"Transcript file not found: {jsonl_path}", "messages": []}

    messages = extract_conversation(jsonl_path, detailed=detailed)

    user_count = sum(1 for m in messages if m.get("role") == "user")
    assistant_count = sum(1 for m in messages if m.get("role") == "assistant")
    tool_count = sum(1 for m in messages if m.get("role") in ("tool_use", "tool_result"))

    return {
        "jsonlPath": str(jsonl_path),
        "detailed": detailed,
        "messageCount": len(messages),
        "userCount": user_count,
        "assistantCount": assistant_count,
        "toolCount": tool_count,
        "messages": messages,
    }


def sanitize_title_for_filename(title: str, max_len: int = 140) -> str:
    cleaned = re.sub(r":\s+", " - ", title)
    cleaned = INVALID_FILENAME_CHARS.sub(" ", cleaned)
    cleaned = MULTISPACE_RE.sub(" ", cleaned).strip(" .")
    if not cleaned:
        cleaned = "Untitled Conversation"
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned


def format_export_stem(title: str, epoch_sec: float) -> str:
    dt = datetime.fromtimestamp(epoch_sec)
    date_str = dt.strftime("%d_%m_%Y")
    safe_title = sanitize_title_for_filename(title)
    return f"{safe_title} ({date_str})"


def resolve_unique_path(directory: Path, stem: str, ext: str, used: set[Path]) -> Path:
    candidate = directory / f"{stem}.{ext}"
    idx = 2
    while candidate in used or candidate.exists():
        candidate = directory / f"{stem} ({idx}).{ext}"
        idx += 1
    used.add(candidate)
    return candidate


def write_markdown(
    output_path: Path,
    conversation: List[Dict[str, str]],
    meta: Dict[str, Any],
    date_label: str,
) -> Tuple[List[Tuple[int, int]], int]:
    title = meta.get("title") or "Claude Conversation"
    project = meta.get("projectName") or ""
    session_kind = meta.get("sessionKind") or "main"
    parent_title = meta.get("parentTitle")
    session_id = meta.get("cliSessionId") or meta.get("id") or ""

    kind_label = {
        "main": "Main Session",
        "btw": "Side Session (btw)",
        "side_task": "Side Session (Task)",
    }.get(session_kind, session_kind)

    header_parts: List[str] = [f"# {title}\n\n"]
    if project:
        header_parts.append(f"- **Project:** {project}\n")
    header_parts.append(f"- **Type:** {kind_label}\n")
    if parent_title:
        header_parts.append(f"- **Parent Session:** {parent_title}\n")
    header_parts.append(f"- **Date:** {date_label}\n")
    if session_id:
        header_parts.append(f"- **Session ID:** `{session_id}`\n")
    header_parts.append(f"- **Messages:** {len(conversation)}\n")
    header_parts.append("\n---\n\n")

    header_str = "".join(header_parts)
    line_cursor = 1 + header_str.count("\n")
    line_ranges: List[Tuple[int, int]] = []
    chunks: List[str] = [header_str]

    for msg in conversation:
        role = msg.get("role", "")
        content = msg.get("content", "")
        if role == "user":
            heading = "## User\n\n"
        elif role == "assistant":
            heading = "## Claude\n\n"
        elif role == "tool_use":
            heading = "### Tool Use\n\n"
        elif role == "tool_result":
            heading = "### Tool Result\n\n"
        elif role == "system":
            heading = "### System\n\n"
        else:
            heading = f"## {role}\n\n"

        block = f"{heading}{content}\n\n---\n\n"
        start_line = line_cursor
        block_lines = block.count("\n")
        end_line = max(start_line, line_cursor + block_lines - 1)
        line_ranges.append((start_line, end_line))
        line_cursor += block_lines
        chunks.append(block)

    full_text = "".join(chunks)
    output_path.write_text(full_text, encoding="utf-8")
    return line_ranges, max(1, line_cursor - 1)


def write_json(
    output_path: Path,
    conversation: List[Dict[str, str]],
    meta: Dict[str, Any],
    date_label: str,
) -> Tuple[List[Tuple[int, int]], int]:
    payload = {
        "title": meta.get("title") or "Claude Conversation",
        "project": meta.get("projectName") or "",
        "project_path": meta.get("projectPath") or "",
        "session_kind": meta.get("sessionKind") or "main",
        "parent_session_id": meta.get("parentSessionId"),
        "parent_title": meta.get("parentTitle"),
        "session_id": meta.get("cliSessionId") or meta.get("id") or "",
        "date": date_label,
        "message_count": len(conversation),
        "messages": conversation,
    }
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    output_path.write_text(text, encoding="utf-8")
    total_lines = text.count("\n") + 1
    line_ranges: List[Tuple[int, int]] = []
    lines = text.splitlines()
    msg_starts = [i + 1 for i, ln in enumerate(lines) if ln == '    {']
    for idx, start in enumerate(msg_starts):
        end = (msg_starts[idx + 1] - 1) if idx + 1 < len(msg_starts) else total_lines - 2
        line_ranges.append((start, max(start, end)))
    return line_ranges, total_lines


def write_html(
    output_path: Path,
    conversation: List[Dict[str, str]],
    meta: Dict[str, Any],
    date_label: str,
) -> Tuple[List[Tuple[int, int]], int]:
    title = html_lib.escape(meta.get("title") or "Claude Conversation")
    project = html_lib.escape(meta.get("projectName") or "")
    session_kind = meta.get("sessionKind") or "main"
    kind_label = html_lib.escape(
        {
            "main": "Main Session",
            "btw": "Side Session (btw)",
            "side_task": "Side Session (Task)",
        }.get(session_kind, session_kind)
    )
    parent_title = meta.get("parentTitle")
    parent_html = (
        f"<span>Parent: {html_lib.escape(parent_title)}</span>" if parent_title else ""
    )

    header_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", sans-serif;
    line-height: 1.6;
    color: #1d1d1f;
    background: #fafafa;
    max-width: 820px;
    margin: 0 auto;
    padding: 36px 24px 64px;
  }}
  header {{
    border-bottom: 1px solid #e5e5ea;
    padding-bottom: 18px;
    margin-bottom: 28px;
  }}
  h1 {{
    font-size: 24px;
    font-weight: 600;
    margin: 0 0 8px;
    letter-spacing: -0.02em;
  }}
  .meta {{
    display: flex;
    flex-wrap: wrap;
    gap: 14px;
    color: #6e6e73;
    font-size: 13px;
  }}
  .msg {{
    background: #fff;
    border: 1px solid #e8e8ed;
    border-radius: 10px;
    padding: 16px 20px;
    margin-bottom: 14px;
  }}
  .msg.user {{ border-left: 3px solid #007aff; }}
  .msg.assistant {{ border-left: 3px solid #8e8e93; }}
  .msg.tool_use, .msg.tool_result {{
    background: #f5f5f7;
    border-left: 3px solid #aeaeb2;
    font-size: 13px;
  }}
  .role {{
    font-size: 12px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #6e6e73;
    margin-bottom: 8px;
  }}
  .content {{
    white-space: pre-wrap;
    word-wrap: break-word;
    font-size: 14.5px;
  }}
</style>
</head>
<body>
<header>
  <h1>{title}</h1>
  <div class="meta">
    <span>Project: {project}</span>
    <span>{kind_label}</span>
    {parent_html}
    <span>{html_lib.escape(date_label)}</span>
    <span>{len(conversation)} messages</span>
  </div>
</header>
"""

    role_names = {
        "user": "User",
        "assistant": "Claude",
        "tool_use": "Tool Use",
        "tool_result": "Tool Result",
        "system": "System",
    }

    parts: List[str] = [header_html]
    line_cursor = 1 + header_html.count("\n")
    line_ranges: List[Tuple[int, int]] = []

    for msg in conversation:
        role = msg.get("role", "message")
        safe_role = html_lib.escape(role)
        label = html_lib.escape(role_names.get(role, role))
        content = html_lib.escape(msg.get("content", ""))
        block = (
            f'<div class="msg {safe_role}"><div class="role">{label}</div>'
            f'<div class="content">{content}</div></div>\n'
        )
        start_line = line_cursor
        block_lines = block.count("\n")
        end_line = max(start_line, line_cursor + block_lines - 1)
        line_ranges.append((start_line, end_line))
        line_cursor += block_lines
        parts.append(block)

    parts.append("</body>\n</html>\n")
    output_path.write_text("".join(parts), encoding="utf-8")
    return line_ranges, line_cursor + 2


SYSTEM_REMINDER_RE = re.compile(r"<system-reminder>.*?</system-reminder>", re.DOTALL | re.IGNORECASE)


def _extract_tools_and_files(jsonl_path: Path) -> Tuple[Dict[str, int], List[str]]:
    tool_counts: Dict[str, int] = {}
    files_seen: List[str] = []
    files_set: set[str] = set()
    path_keys = ("file_path", "path", "notebook_path", "TargetFile", "AbsolutePath")

    try:
        with open(jsonl_path, "rb") as f:
            for raw in f:
                if b'"tool_use"' not in raw:
                    continue
                try:
                    entry = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(entry, dict):
                    continue
                blocks = []
                if entry.get("type") == "assistant":
                    msg = entry.get("message")
                    if isinstance(msg, dict) and isinstance(msg.get("content"), list):
                        blocks = msg["content"]
                elif entry.get("type") == "tool_use" and isinstance(entry.get("tool"), dict):
                    blocks = [{"type": "tool_use", **entry["tool"]}]

                for item in blocks:
                    if not isinstance(item, dict) or item.get("type") != "tool_use":
                        continue
                    name = item.get("name")
                    if isinstance(name, str) and name:
                        tool_counts[name] = tool_counts.get(name, 0) + 1
                    inp = item.get("input")
                    if isinstance(inp, dict):
                        for pk in path_keys:
                            val = inp.get(pk)
                            if isinstance(val, str) and val.strip() and val not in files_set:
                                files_set.add(val)
                                files_seen.append(val)
    except Exception:
        pass

    return tool_counts, files_seen


def _summarize_turn_for_map(content: str, max_len: int = 110) -> str:
    cleaned = SYSTEM_REMINDER_RE.sub("", content)
    cleaned = XML_TAG_RE.sub("", cleaned)
    cleaned = MULTISPACE_RE.sub(" ", cleaned).strip()
    if not cleaned:
        return "(system / non-text turn)"
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def _build_structure_map_data(
    companion_path: Path,
    jsonl_path: Path,
    conversation: List[Dict[str, str]],
    line_ranges: List[Tuple[int, int]],
    total_lines: int,
    meta: Dict[str, Any],
    date_label: str,
) -> Dict[str, Any]:
    title = meta.get("title") or "Claude Conversation"
    project = meta.get("projectName") or ""
    session_kind = meta.get("sessionKind") or "main"
    kind_label = {
        "main": "Main Session",
        "btw": "Side Session (btw)",
        "side_task": "Side Session (Task)",
    }.get(session_kind, session_kind)
    parent_title = meta.get("parentTitle")
    session_id = meta.get("cliSessionId") or meta.get("id") or ""

    total_chars = sum(len(m.get("content", "")) for m in conversation)
    est_tokens = max(1, total_chars // 4)
    user_turns = sum(1 for m in conversation if m.get("role") == "user")
    asst_turns = sum(1 for m in conversation if m.get("role") == "assistant")

    tool_counts, files_touched = _extract_tools_and_files(jsonl_path)
    top_tools = dict(sorted(tool_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:15])

    role_labels = {
        "user": "User",
        "assistant": "Claude",
        "tool_use": "Tool Use",
        "tool_result": "Tool Result",
        "system": "System",
    }

    turns: List[Dict[str, Any]] = []
    for idx, msg in enumerate(conversation, start=1):
        role = role_labels.get(msg.get("role", ""), msg.get("role", ""))
        ts_raw = msg.get("timestamp", "")
        time_str = ""
        if isinstance(ts_raw, str) and ts_raw:
            ts_val = _parse_iso_ts(ts_raw)
            if ts_val is not None:
                time_str = datetime.fromtimestamp(ts_val).strftime("%H:%M")

        start_line: Optional[int] = None
        end_line: Optional[int] = None
        if idx - 1 < len(line_ranges):
            start_line, end_line = line_ranges[idx - 1]

        toks = max(1, len(msg.get("content", "")) // 4)
        summary = _summarize_turn_for_map(msg.get("content", ""))
        turns.append(
            {
                "index": idx,
                "role": role,
                "time": time_str,
                "start_line": start_line,
                "end_line": end_line,
                "estimated_tokens": toks,
                "summary": summary,
            }
        )

    return {
        "title": title,
        "transcript_file": companion_path.name,
        "total_lines": total_lines,
        "estimated_tokens": est_tokens,
        "project": project,
        "session_kind": session_kind,
        "kind_label": kind_label,
        "parent_title": parent_title,
        "session_id": session_id,
        "date": date_label,
        "turn_counts": {
            "total": len(conversation),
            "user": user_turns,
            "assistant": asst_turns,
        },
        "tools_used": top_tools,
        "files_referenced": files_touched[:40],
        "files_referenced_total": len(files_touched),
        "turns": turns,
    }


def write_structure_map(
    map_path: Path,
    companion_path: Path,
    jsonl_path: Path,
    conversation: List[Dict[str, str]],
    line_ranges: List[Tuple[int, int]],
    total_lines: int,
    meta: Dict[str, Any],
    date_label: str,
) -> None:
    data = _build_structure_map_data(
        companion_path=companion_path,
        jsonl_path=jsonl_path,
        conversation=conversation,
        line_ranges=line_ranges,
        total_lines=total_lines,
        meta=meta,
        date_label=date_label,
    )

    out: List[str] = [
        f"# Structure Map: {data['title']}\n",
        f"- **Transcript File:** `{data['transcript_file']}` ({data['total_lines']:,} lines, ~{data['estimated_tokens']:,} tokens)\n",
    ]
    if data["project"]:
        out.append(f"- **Project:** {data['project']}\n")
    out.append(f"- **Type:** {data['kind_label']}\n")
    if data["parent_title"]:
        out.append(f"- **Parent Session:** {data['parent_title']}\n")
    out.append(f"- **Date:** {data['date']}\n")
    if data["session_id"]:
        out.append(f"- **Session ID:** `{data['session_id']}`\n")
    tc = data["turn_counts"]
    out.append(f"- **Turns:** {tc['total']} total ({tc['user']} user, {tc['assistant']} assistant)\n")

    if data["tools_used"]:
        tools_str = ", ".join(f"`{k}` ×{v}" for k, v in data["tools_used"].items())
        out.append(f"\n## Tools Used\n\n{tools_str}\n")

    if data["files_referenced"]:
        out.append("\n## Files Referenced\n\n")
        for fp in data["files_referenced"]:
            out.append(f"- `{fp}`\n")
        extra = data["files_referenced_total"] - len(data["files_referenced"])
        if extra > 0:
            out.append(f"- *…and {extra} more*\n")

    out.append("\n## Turn Index\n\n")
    out.append("| # | Role | Time | Lines | ~Tokens | Summary |\n")
    out.append("|---:|---|---|---|---:|---|\n")

    for t in data["turns"]:
        if t["start_line"] is not None and t["end_line"] is not None:
            lines_col = f"L{t['start_line']}–L{t['end_line']}"
        else:
            lines_col = "—"
        summary = t["summary"].replace("|", "\\|")
        out.append(
            f"| {t['index']} | {t['role']} | {t['time']} | {lines_col} | {t['estimated_tokens']:,} | {summary} |\n"
        )

    map_path.write_text("".join(out), encoding="utf-8")


def write_structure_map_json(
    map_path: Path,
    companion_path: Path,
    jsonl_path: Path,
    conversation: List[Dict[str, str]],
    line_ranges: List[Tuple[int, int]],
    total_lines: int,
    meta: Dict[str, Any],
    date_label: str,
) -> None:
    data = _build_structure_map_data(
        companion_path=companion_path,
        jsonl_path=jsonl_path,
        conversation=conversation,
        line_ranges=line_ranges,
        total_lines=total_lines,
        meta=meta,
        date_label=date_label,
    )
    payload = {
        "title": data["title"],
        "transcript_file": data["transcript_file"],
        "total_lines": data["total_lines"],
        "estimated_tokens": data["estimated_tokens"],
        "project": data["project"],
        "session_kind": data["session_kind"],
        "parent_title": data["parent_title"],
        "session_id": data["session_id"],
        "date": data["date"],
        "turn_counts": data["turn_counts"],
        "tools_used": data["tools_used"],
        "files_referenced": data["files_referenced"],
        "turns": data["turns"],
    }
    map_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def export_sessions(payload: Dict[str, Any]) -> Dict[str, Any]:
    output_dir = Path(os.path.expanduser(payload.get("outputDir") or "~/Desktop/Claude logs"))
    fmt = (payload.get("format") or "markdown").lower()
    detailed = bool(payload.get("detailed", False))
    date_field = payload.get("dateField") or "lastActivityAt"
    organize_by_project = bool(payload.get("organizeByProject", False))
    include_structure_map = bool(payload.get("includeStructureMap", False))
    structure_map_format = (payload.get("structureMapFormat") or "markdown").lower()
    if structure_map_format not in ("markdown", "json"):
        structure_map_format = "markdown"
    structure_map_location = payload.get("structureMapLocation") or "besideTranscript"
    items = payload.get("sessions") or []

    ext_map = {"markdown": "md", "html": "html", "json": "json"}
    if fmt not in ext_map:
        return {"error": f"Unsupported format: {fmt}", "exported": [], "skipped": [], "errors": []}
    ext = ext_map[fmt]

    output_dir.mkdir(parents=True, exist_ok=True)

    exported: List[Dict[str, Any]] = []
    skipped: List[str] = []
    errors: List[str] = []
    used_paths: set[Path] = set()

    for item in items:
        jsonl_str = item.get("jsonlPath")
        title = item.get("title") or "Untitled Conversation"
        if not jsonl_str:
            errors.append(f"Missing jsonlPath for {title}")
            continue

        jsonl_path = Path(jsonl_str)
        if not jsonl_path.exists():
            errors.append(f"File missing for {title}")
            continue

        try:
            conversation = extract_conversation(jsonl_path, detailed=detailed)
            if not conversation:
                skipped.append(title)
                continue

            epoch_val = item.get(date_field) or item.get("lastActivityAt") or item.get("createdAt") or jsonl_path.stat().st_mtime
            epoch_sec = float(epoch_val)
            dt = datetime.fromtimestamp(epoch_sec)
            date_label = dt.strftime("%d_%m_%Y %H:%M")

            target_dir = output_dir
            if organize_by_project:
                proj_folder = sanitize_title_for_filename(item.get("projectName") or SCRATCH_NAME, max_len=80)
                target_dir = output_dir / proj_folder
                target_dir.mkdir(parents=True, exist_ok=True)

            stem = format_export_stem(title, epoch_sec)
            out_path = resolve_unique_path(target_dir, stem, ext, used_paths)

            if fmt == "markdown":
                line_ranges, total_lines = write_markdown(out_path, conversation, item, date_label)
            elif fmt == "html":
                line_ranges, total_lines = write_html(out_path, conversation, item, date_label)
            elif fmt == "json":
                line_ranges, total_lines = write_json(out_path, conversation, item, date_label)
            else:
                line_ranges, total_lines = [], 0

            map_path_str: Optional[str] = None
            if include_structure_map:
                map_dir = (target_dir / "Maps") if structure_map_location == "mapsSubfolder" else target_dir
                map_dir.mkdir(parents=True, exist_ok=True)
                map_ext = "map.json" if structure_map_format == "json" else "map.md"
                map_path = map_dir / f"{out_path.stem}.{map_ext}"
                map_writer = write_structure_map_json if structure_map_format == "json" else write_structure_map
                map_writer(
                    map_path=map_path,
                    companion_path=out_path,
                    jsonl_path=jsonl_path,
                    conversation=conversation,
                    line_ranges=line_ranges,
                    total_lines=total_lines,
                    meta=item,
                    date_label=date_label,
                )
                map_path_str = str(map_path)

            exported.append(
                {
                    "id": item.get("id"),
                    "title": title,
                    "path": str(out_path),
                    "mapPath": map_path_str,
                    "messageCount": len(conversation),
                }
            )
        except Exception as exc:
            errors.append(f"{title}: {exc}")

    return {
        "outputDir": str(output_dir),
        "exported": exported,
        "skipped": skipped,
        "errors": errors,
    }


def search_sessions_content(query: str, max_results: int = 100) -> Dict[str, Any]:
    q = query.strip().lower()
    if not q:
        return {"query": query, "matches": []}

    q_bytes = q.encode("utf-8")
    index = discover_sessions()
    matches: List[Dict[str, Any]] = []

    for s in index["sessions"]:
        jsonl_path = Path(s["jsonlPath"])
        if not jsonl_path.exists():
            continue
        try:
            raw = jsonl_path.read_bytes().lower()
            if q_bytes in raw:
                matches.append({"id": s["id"], "title": s["title"]})
                if len(matches) >= max_results:
                    break
        except Exception:
            continue

    return {"query": query, "matches": matches}


def main() -> int:
    parser = argparse.ArgumentParser(description="Claudistill Python Bridge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="List all discovered sessions as JSON")

    p_prev = sub.add_parser("preview", help="Preview a session's messages")
    p_prev.add_argument("--jsonl", required=True, help="Path to JSONL file")
    p_prev.add_argument("--detailed", action="store_true", help="Include tool calls and system events")

    sub.add_parser("export", help="Export sessions specified via JSON on stdin")

    p_search = sub.add_parser("search", help="Full-text search across transcripts")
    p_search.add_argument("--query", required=True, help="Search query")

    args = parser.parse_args()

    if args.cmd == "list":
        result = discover_sessions()
    elif args.cmd == "preview":
        result = preview_session(Path(args.jsonl), detailed=args.detailed)
    elif args.cmd == "export":
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        result = export_sessions(payload)
    elif args.cmd == "search":
        result = search_sessions_content(args.query)
    else:
        result = {"error": f"Unknown command: {args.cmd}"}

    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
