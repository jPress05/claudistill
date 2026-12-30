from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "bridge"))

import session_bridge as sb  # noqa: E402


def _write_jsonl(path: Path, entries: list[dict]) -> Path:
    with open(path, "w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry) + "\n")
    return path


def _user_entry(content, timestamp: str, cwd: str = "/tmp/demo-project") -> dict:
    return {
        "type": "user",
        "timestamp": timestamp,
        "cwd": cwd,
        "message": {"role": "user", "content": content},
    }


def _assistant_entry(content, timestamp: str) -> dict:
    return {
        "type": "assistant",
        "timestamp": timestamp,
        "message": {"role": "assistant", "content": content},
    }


def _queued_command_entry(
    prompt,
    origin_kind: str,
    timestamp: str,
    command_mode: str = "prompt",
    extra_origin: dict | None = None,
) -> dict:
    origin = {"kind": origin_kind}
    if extra_origin:
        origin.update(extra_origin)
    return {
        "type": "attachment",
        "timestamp": timestamp,
        "attachment": {
            "type": "queued_command",
            "prompt": prompt,
            "origin": origin,
            "commandMode": command_mode,
            "timestamp": timestamp,
        },
    }


class TestQueuedCommandExtraction(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_string_and_list_prompts_and_image_only_skipped(self) -> None:
        jsonl = _write_jsonl(
            self.tmp / "prompts.jsonl",
            [
                _user_entry("Initial question", "2026-05-01T10:00:00.000Z"),
                _assistant_entry(
                    [{"type": "text", "text": "Working on it."}],
                    "2026-05-01T10:00:10.000Z",
                ),
                _queued_command_entry(
                    "Mid-run string message",
                    origin_kind="human",
                    timestamp="2026-05-01T10:00:05.000Z",
                ),
                _queued_command_entry(
                    [
                        {"type": "image", "source": {"type": "base64", "data": "AAAA"}},
                        {"type": "text", "text": "List text part 1"},
                        {"type": "text", "text": "List text part 2"},
                    ],
                    origin_kind="human",
                    timestamp="2026-05-01T10:00:12.000Z",
                ),
                _queued_command_entry(
                    [{"type": "image", "source": {"type": "base64", "data": "BBBB"}}],
                    origin_kind="human",
                    timestamp="2026-05-01T10:00:13.000Z",
                ),
                _queued_command_entry(
                    "   \n\t  ",
                    origin_kind="human",
                    timestamp="2026-05-01T10:00:14.000Z",
                ),
                _queued_command_entry(
                    None,
                    origin_kind="human",
                    timestamp="2026-05-01T10:00:15.000Z",
                ),
                _assistant_entry(
                    [{"type": "text", "text": "Done."}],
                    "2026-05-01T10:00:20.000Z",
                ),
            ],
        )

        for detailed in (False, True):
            conv = sb.extract_conversation(jsonl, detailed=detailed)
            self.assertEqual(
                [(m["role"], m["content"]) for m in conv],
                [
                    ("user", "Initial question"),
                    ("assistant", "Working on it."),
                    ("user", "Mid-run string message"),
                    ("user", "List text part 1\nList text part 2"),
                    ("assistant", "Done."),
                ],
            )

        stats = sb.fast_jsonl_stats(jsonl, {})
        self.assertEqual(stats["userCount"], 3)
        self.assertEqual(stats["assistantCount"], 2)
        self.assertEqual(stats["messageCount"], 5)

    def test_excludes_task_notifications_and_peer_messages(self) -> None:
        jsonl = _write_jsonl(
            self.tmp / "origins.jsonl",
            [
                _user_entry("Start task", "2026-05-01T10:00:00.000Z"),
                _queued_command_entry(
                    "<task-notification>Background job finished</task-notification>",
                    origin_kind="task-notification",
                    command_mode="task-notification",
                    timestamp="2026-05-01T10:00:05.000Z",
                    extra_origin={"producer": "session-task"},
                ),
                _queued_command_entry(
                    "Message from peer subagent with prompt commandMode",
                    origin_kind="peer",
                    command_mode="prompt",
                    timestamp="2026-05-01T10:00:06.000Z",
                ),
                {
                    "type": "attachment",
                    "timestamp": "2026-05-01T10:00:07.000Z",
                    "attachment": {
                        "type": "queued_command",
                        "prompt": "Missing origin should be ignored",
                        "commandMode": "prompt",
                    },
                },
                _queued_command_entry(
                    "Actual human follow-up",
                    origin_kind="human",
                    command_mode="prompt",
                    timestamp="2026-05-01T10:00:08.000Z",
                ),
                _assistant_entry(
                    [{"type": "text", "text": "Acknowledged."}],
                    "2026-05-01T10:00:10.000Z",
                ),
            ],
        )

        for detailed in (False, True):
            conv = sb.extract_conversation(jsonl, detailed=detailed)
            self.assertEqual(
                [(m["role"], m["content"]) for m in conv],
                [
                    ("user", "Start task"),
                    ("user", "Actual human follow-up"),
                    ("assistant", "Acknowledged."),
                ],
            )

        stats = sb.fast_jsonl_stats(jsonl, {})
        self.assertEqual(stats["userCount"], 2)
        self.assertEqual(stats["assistantCount"], 1)
        self.assertEqual(stats["messageCount"], 3)

    def test_preserves_message_starting_with_system_reminder(self) -> None:
        sysrem_text = (
            "<system-reminder>\nMode changed.\n</system-reminder>\n"
            "Please keep going with the refactor."
        )
        jsonl = _write_jsonl(
            self.tmp / "sysrem.jsonl",
            [
                _user_entry("Begin refactor", "2026-05-01T10:00:00.000Z"),
                _queued_command_entry(
                    [{"type": "text", "text": sysrem_text}],
                    origin_kind="human",
                    timestamp="2026-05-01T10:00:02.000Z",
                ),
                _assistant_entry(
                    [{"type": "text", "text": "Continuing refactor."}],
                    "2026-05-01T10:00:05.000Z",
                ),
            ],
        )

        for detailed in (False, True):
            conv = sb.extract_conversation(jsonl, detailed=detailed)
            self.assertEqual(len(conv), 3)
            self.assertEqual(conv[1]["role"], "user")
            self.assertEqual(conv[1]["content"], sysrem_text)

        stats = sb.fast_jsonl_stats(jsonl, {})
        self.assertEqual(stats["userCount"], 2)
        self.assertEqual(stats["assistantCount"], 1)
        self.assertEqual(stats["messageCount"], 3)

        # Verify structure map summary strips <system-reminder> while keeping the user text
        self.assertEqual(
            sb._summarize_turn_for_map(sysrem_text),
            "Please keep going with the refactor.",
        )

    def test_preserves_log_file_order_when_timestamps_disagree(self) -> None:
        jsonl = _write_jsonl(
            self.tmp / "order.jsonl",
            [
                _user_entry("Turn 1", "2026-05-01T10:00:00.000Z"),
                _assistant_entry(
                    [{"type": "text", "text": "Turn 2 finished at 10:05"}],
                    "2026-05-01T10:05:00.000Z",
                ),
                # Sent earlier (10:01) while assistant was running, logged after Turn 2
                _queued_command_entry(
                    "Turn 3 sent at 10:01",
                    origin_kind="human",
                    timestamp="2026-05-01T10:01:00.000Z",
                ),
                _assistant_entry(
                    [{"type": "text", "text": "Turn 4 reply"}],
                    "2026-05-01T10:06:00.000Z",
                ),
            ],
        )

        conv = sb.extract_conversation(jsonl, detailed=False)
        self.assertEqual(
            [m["content"] for m in conv],
            [
                "Turn 1",
                "Turn 2 finished at 10:05",
                "Turn 3 sent at 10:01",
                "Turn 4 reply",
            ],
        )
        self.assertEqual(conv[2]["role"], "user")
        self.assertEqual(conv[2]["timestamp"], "2026-05-01T10:01:00.000Z")

    def test_no_text_based_deduplication_and_compaction_summary_untouched(self) -> None:
        compaction = (
            "This session is being continued from a previous conversation.\n"
            "The user earlier said: Please run the tests."
        )
        jsonl = _write_jsonl(
            self.tmp / "dups.jsonl",
            [
                _user_entry("Please run the tests.", "2026-05-01T10:00:00.000Z"),
                _assistant_entry(
                    [{"type": "text", "text": "Running tests."}],
                    "2026-05-01T10:00:10.000Z",
                ),
                _queued_command_entry(
                    "Please run the tests.",
                    origin_kind="human",
                    timestamp="2026-05-01T10:00:05.000Z",
                ),
                _user_entry(compaction, "2026-05-01T10:01:00.000Z"),
            ],
        )

        conv = sb.extract_conversation(jsonl, detailed=False)
        self.assertEqual(
            [(m["role"], m["content"]) for m in conv],
            [
                ("user", "Please run the tests."),
                ("assistant", "Running tests."),
                ("user", "Please run the tests."),
                ("user", compaction),
            ],
        )
        stats = sb.fast_jsonl_stats(jsonl, {})
        self.assertEqual(stats["userCount"], 3)
        self.assertEqual(stats["messageCount"], 4)

    def test_both_export_modes_and_structure_map_line_ranges(self) -> None:
        jsonl = _write_jsonl(
            self.tmp / "export_modes.jsonl",
            [
                _user_entry("First prompt", "2026-05-01T10:00:00.000Z"),
                _assistant_entry(
                    [
                        {"type": "text", "text": "Checking files."},
                        {
                            "type": "tool_use",
                            "name": "Read",
                            "input": {"file_path": "/tmp/demo.py"},
                        },
                    ],
                    "2026-05-01T10:00:10.000Z",
                ),
                {
                    "type": "tool_result",
                    "timestamp": "2026-05-01T10:00:11.000Z",
                    "result": {"output": "print('hi')"},
                },
                _queued_command_entry(
                    "Queued while running\nSecond line of queued message",
                    origin_kind="human",
                    timestamp="2026-05-01T10:00:08.000Z",
                ),
                _queued_command_entry(
                    "Ignore peer noise",
                    origin_kind="peer",
                    command_mode="prompt",
                    timestamp="2026-05-01T10:00:09.000Z",
                ),
                {
                    "type": "system",
                    "timestamp": "2026-05-01T10:00:12.000Z",
                    "message": "Context compacted",
                },
                _assistant_entry(
                    [{"type": "text", "text": "All set."}],
                    "2026-05-01T10:00:15.000Z",
                ),
            ],
        )

        session_meta = {
            "id": "sess-1",
            "cliSessionId": "cli-1",
            "title": "Mid-Run Export Test",
            "projectName": "Demo",
            "projectPath": "/tmp/demo",
            "sessionKind": "main",
            "lastActivityAt": 1777630000.0,
            "jsonlPath": str(jsonl),
        }

        expected_cases = [
            (
                False,
                [
                    ("User", "## User", "First prompt"),
                    ("Claude", "## Claude", "Checking files."),
                    ("User", "## User", "Queued while running"),
                    ("Claude", "## Claude", "All set."),
                ],
                2,
                2,
            ),
            (
                True,
                [
                    ("User", "## User", "First prompt"),
                    ("Claude", "## Claude", "Checking files."),
                    ("Tool Result", "### Tool Result", "print('hi')"),
                    ("User", "## User", "Queued while running"),
                    ("System", "### System", "Context compacted"),
                    ("Claude", "## Claude", "All set."),
                ],
                2,
                2,
            ),
        ]

        for detailed, expected_turns, exp_users, exp_asst in expected_cases:
            for map_fmt in ("markdown", "json"):
                out_dir = self.tmp / f"out_{detailed}_{map_fmt}"
                res = sb.export_sessions(
                    {
                        "outputDir": str(out_dir),
                        "format": "markdown",
                        "detailed": detailed,
                        "includeStructureMap": True,
                        "structureMapFormat": map_fmt,
                        "sessions": [session_meta],
                    }
                )
                self.assertEqual(res["errors"], [])
                self.assertEqual(len(res["exported"]), 1)
                item = res["exported"][0]
                self.assertEqual(item["messageCount"], len(expected_turns))

                md_text = Path(item["path"]).read_text(encoding="utf-8")
                self.assertIn(f"- **Messages:** {len(expected_turns)}\n", md_text)
                self.assertNotIn("Ignore peer noise", md_text)
                md_lines = md_text.splitlines()

                map_path = Path(item["mapPath"])
                if map_fmt == "json":
                    map_data = json.loads(map_path.read_text(encoding="utf-8"))
                    self.assertEqual(map_data["turn_counts"]["total"], len(expected_turns))
                    self.assertEqual(map_data["turn_counts"]["user"], exp_users)
                    self.assertEqual(map_data["turn_counts"]["assistant"], exp_asst)
                    self.assertEqual(len(map_data["turns"]), len(expected_turns))
                    for idx, (turn, (role_label, heading, snippet)) in enumerate(
                        zip(map_data["turns"], expected_turns), start=1
                    ):
                        self.assertEqual(turn["index"], idx)
                        self.assertEqual(turn["role"], role_label)
                        slice_lines = md_lines[turn["start_line"] - 1 : turn["end_line"]]
                        self.assertEqual(slice_lines[0], heading)
                        self.assertIn(snippet, "\n".join(slice_lines))
                else:
                    map_text = map_path.read_text(encoding="utf-8")
                    self.assertIn(
                        f"- **Turns:** {len(expected_turns)} total ({exp_users} user, {exp_asst} assistant)\n",
                        map_text,
                    )
                    rows = re.findall(
                        r"^\| (\d+) \| ([^|]+) \| [^|]* \| L(\d+)–L(\d+) \|",
                        map_text,
                        flags=re.MULTILINE,
                    )
                    self.assertEqual(len(rows), len(expected_turns))
                    for idx, (row, (role_label, heading, snippet)) in enumerate(
                        zip(rows, expected_turns), start=1
                    ):
                        row_idx, row_role, start_s, end_s = row
                        self.assertEqual(int(row_idx), idx)
                        self.assertEqual(row_role.strip(), role_label)
                        slice_lines = md_lines[int(start_s) - 1 : int(end_s)]
                        self.assertEqual(slice_lines[0], heading)
                        self.assertIn(snippet, "\n".join(slice_lines))

        # Preview counts must match extract_conversation and fast_jsonl_stats
        prev_nd = sb.preview_session(jsonl, detailed=False)
        stats = sb.fast_jsonl_stats(jsonl, {})
        self.assertEqual(prev_nd["messageCount"], stats["messageCount"])
        self.assertEqual(prev_nd["userCount"], stats["userCount"])
        self.assertEqual(prev_nd["assistantCount"], stats["assistantCount"])

    def test_session_without_mid_run_messages_unchanged(self) -> None:
        jsonl = _write_jsonl(
            self.tmp / "plain.jsonl",
            [
                _user_entry("Hello", "2026-05-01T10:00:00.000Z"),
                _assistant_entry(
                    [{"type": "text", "text": "Hi there!"}],
                    "2026-05-01T10:00:05.000Z",
                ),
            ],
        )
        out_path = self.tmp / "plain.md"
        conv = sb.extract_conversation(jsonl, detailed=False)
        meta = {
            "title": "Plain Session",
            "projectName": "Demo",
            "sessionKind": "main",
            "cliSessionId": "plain-1",
        }
        line_ranges, total_lines = sb.write_markdown(out_path, conv, meta, "01_05_2026 10:00")
        expected = (
            "# Plain Session\n\n"
            "- **Project:** Demo\n"
            "- **Type:** Main Session\n"
            "- **Date:** 01_05_2026 10:00\n"
            "- **Session ID:** `plain-1`\n"
            "- **Messages:** 2\n"
            "\n---\n\n"
            "## User\n\n"
            "Hello\n\n"
            "---\n\n"
            "## Claude\n\n"
            "Hi there!\n\n"
            "---\n\n"
        )
        self.assertEqual(out_path.read_text(encoding="utf-8"), expected)
        self.assertEqual(len(line_ranges), 2)
        self.assertEqual(total_lines, len(expected.splitlines()))

    def test_old_cached_counts_are_not_reused(self) -> None:
        jsonl = _write_jsonl(
            self.tmp / "cached.jsonl",
            [
                _user_entry("First", "2026-05-01T10:00:00.000Z"),
                _assistant_entry(
                    [{"type": "text", "text": "Reply"}],
                    "2026-05-01T10:00:05.000Z",
                ),
                _queued_command_entry(
                    "Mid-run user turn",
                    origin_kind="human",
                    timestamp="2026-05-01T10:00:03.000Z",
                ),
            ],
        )
        stat = jsonl.stat()
        self.assertNotEqual(sb.INDEX_CACHE_PATH.name, "index_cache_v1.json")

        # Simulate a legacy v1 cache entry with matching mtime_ns and size but stale counts
        legacy_cache = {
            str(jsonl): {
                "mtime_ns": stat.st_mtime_ns,
                "size": stat.st_size,
                "userCount": 1,
                "assistantCount": 1,
                "messageCount": 2,
                "firstTs": None,
                "lastTs": None,
                "cwd": "/tmp/demo-project",
                "jsonlTitle": None,
                "firstUserPreview": "First",
            }
        }
        prev_entry = legacy_cache[str(jsonl)]
        refreshed = sb.fast_jsonl_stats(jsonl, legacy_cache)
        self.assertIsNot(refreshed, prev_entry)
        self.assertEqual(refreshed["cacheVersion"], sb.INDEX_CACHE_VERSION)
        self.assertEqual(refreshed["userCount"], 2)
        self.assertEqual(refreshed["assistantCount"], 1)
        self.assertEqual(refreshed["messageCount"], 3)

        # Subsequent lookup with matching version, mtime_ns, and size should hit cache
        hit = sb.fast_jsonl_stats(jsonl, legacy_cache)
        self.assertIs(hit, refreshed)


if __name__ == "__main__":
    unittest.main()
