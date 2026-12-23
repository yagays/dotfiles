import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "dot_config/herdr/hooks/summary.py"
spec = importlib.util.spec_from_file_location("summary", SCRIPT)
summary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summary)


def reported_tokens(command):
    return dict(command[i + 1].split("=", 1) for i, arg in enumerate(command) if arg == "--token")


class SummaryTests(unittest.TestCase):
    def invoke(self, payload, backend="codex", environment=None, tokens=None, patch_peer=True):
        env = {
            "HERDR_ENV": "1", "HERDR_PANE_ID": "w1:p2",
            "HERDR_SOCKET_PATH": "/tmp/herdr-test.sock",
        }
        if environment is not None:
            env = environment
        # Keep tests away from the real Herdr CLI and Claude session registry.
        pane = {"tokens": tokens or {}}
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, env, clear=True))
            stack.enter_context(patch.object(sys, "argv", [str(SCRIPT), backend]))
            stack.enter_context(patch.object(sys, "stdin", io.StringIO(json.dumps(payload))))
            stack.enter_context(patch.object(summary, "log_event"))
            stack.enter_context(patch.object(summary, "resolve_pane_id", return_value=env.get("HERDR_PANE_ID")))
            stack.enter_context(patch.object(summary, "herdr_json", return_value={"pane": pane}))
            if patch_peer:
                stack.enter_context(patch.object(summary, "update_peer_name"))
            return summary.main()

    def write_registry(self, directory, entries):
        sessions = Path(directory) / "sessions"
        sessions.mkdir()
        for pid, entry in entries.items():
            (sessions / f"{pid}.json").write_text(entry if isinstance(entry, str) else json.dumps(entry))

    def test_peer_name_comes_from_the_nearest_claude_process_registry(self):
        with tempfile.TemporaryDirectory() as directory:
            # 200 hosts this hook; 100 is an outer Claude Code that launched the shell.
            self.write_registry(directory, {200: {"name": "demo-app-1a"}, 100: {"name": "outer-session"}, 999: {"name": "unrelated"}})
            with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": directory}), patch.object(summary, "ancestor_pids", return_value=[300, 250, 200, 100]):
                self.assertEqual(summary.claude_peer_name(), "demo-app-1a")

    def test_peer_name_is_sanitized_and_never_borrowed_from_an_outer_session(self):
        cases = [
            ({200: {"name": "サンプルの\x00出力\n確認 "}}, "サンプルの出力 確認"),
            ({200: {"name": " \x07 "}, 100: {"name": "outer-session"}}, None),
            ({200: {"pid": 200}, 100: {"name": "outer-session"}}, None),
            ({200: '{"name": "demo-ap', 100: {"name": "outer-session"}}, None),
            ({}, None),
        ]
        for entries, expected in cases:
            with self.subTest(entries=entries), tempfile.TemporaryDirectory() as directory:
                self.write_registry(directory, entries)
                with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": directory}), patch.object(summary, "ancestor_pids", return_value=[300, 200, 100]):
                    self.assertEqual(summary.claude_peer_name(), expected)

    def test_ancestor_pids_are_nearest_first_and_stop_on_cycles(self):
        ps = subprocess.CompletedProcess("ps", 0, stdout="300 200\n200 100\n100 200\n999 1\n")
        with patch.object(os, "getpid", return_value=300), patch.object(subprocess, "run", return_value=ps):
            self.assertEqual(summary.ancestor_pids(), [300, 200, 100])

    def test_peer_name_uses_its_own_source_and_falls_back_to_the_agent_label(self):
        for name, expected in (("demo-app-1a", "demo-app-1a"), (None, "claude")):
            with self.subTest(name=name), patch.object(subprocess, "run") as run:
                summary.report_peer_name("w1:p2", name)
            command = run.call_args.args[0]
            self.assertEqual(command[command.index("--source") + 1], summary.PEER_SOURCE)
            self.assertNotEqual(summary.PEER_SOURCE, summary.SOURCE)
            self.assertEqual(reported_tokens(command), {summary.PEER_TOKEN: expected})
            self.assertNotIn("--ttl-ms", command)

    def test_claude_hooks_refresh_the_peer_name_even_when_the_summary_is_preserved(self):
        events = [
            ({"hook_event_name": "SessionStart", "source": "resume", "session_id": "same"}, {"summary": "作業要約", summary.SESSION_TOKEN: "claude:same"}),
            ({"hook_event_name": "UserPromptSubmit", "session_id": "same", "prompt": "続けて"}, {}),
        ]
        for payload, tokens in events:
            with self.subTest(event=payload["hook_event_name"]), patch.object(summary, "update_peer_name") as update, patch.object(summary, "report"), patch.object(summary, "generate_title", return_value="作業要約"):
                self.invoke(payload, backend="claude", tokens=tokens, patch_peer=False)
            update.assert_called_once_with("w1:p2")

    def test_peer_name_is_claude_only_and_skipped_for_session_end(self):
        cases = [
            ("codex", {"hook_event_name": "UserPromptSubmit", "session_id": "same", "prompt": "続けて"}),
            ("claude", {"hook_event_name": "SessionEnd", "session_id": "same"}),
        ]
        for backend, payload in cases:
            with self.subTest(backend=backend), patch.object(summary, "update_peer_name") as update, patch.object(summary, "report"), patch.object(summary, "generate_title", return_value="作業要約"):
                self.invoke(payload, backend=backend, patch_peer=False)
            update.assert_not_called()

    def test_peer_name_failure_does_not_block_the_summary(self):
        failures = (FileNotFoundError(), subprocess.TimeoutExpired("herdr", 2), subprocess.CalledProcessError(1, "herdr"))
        for error in failures:
            with self.subTest(error=type(error).__name__), patch.object(summary, "report_peer_name", side_effect=error), patch.object(summary, "claude_peer_name", return_value="demo-app-1a"), patch.object(summary, "report") as report, patch.object(summary, "generate_title", return_value="作業要約"):
                self.invoke({"hook_event_name": "UserPromptSubmit", "prompt": "続けて"}, backend="claude", patch_peer=False)
            self.assertEqual(report.call_args.args[2], "作業要約")

    def test_prompt_reports_a_title_to_its_own_pane(self):
        with patch.object(summary, "report") as report, patch.object(summary, "generate_title", return_value="認証エラーの調査") as generate:
            self.assertEqual(self.invoke({"hook_event_name": "UserPromptSubmit", "prompt": "認証エラーを調べて"}), 0)
        self.assertEqual(generate.call_count, 1)
        clear, update = report.call_args_list
        self.assertEqual(clear.args[0], "w1:p2")
        self.assertEqual(update.args, ("w1:p2", clear.args[1] + 1, "認証エラーの調査"))

    def test_agy_updates_only_on_the_first_invocation_of_a_top_level_turn(self):
        data = {
            "hookEventName": "PreInvocation", "conversationId": "main",
            "rootConversationId": "main", "invocationNum": 0,
            "lastUserInput": "認証を調べて", "transcriptPath": "/session/transcript.jsonl",
        }
        events = [
            data, dict(data, invocationNum=1), dict(data, conversationId="child"),
            dict(data, lastUserInput=" "), dict(data, conversationId=None),
            dict(data, hookEventName="Stop"), dict(data, rootConversationId=None),
        ]
        with contextlib.redirect_stdout(io.StringIO()) as output, \
                patch.object(summary, "detach_summary", return_value=True) as detach, \
                patch.object(summary, "generate_title", return_value="認証の調査") as generate, \
                patch.object(summary, "report") as report:
            for event in events:
                self.assertEqual(self.invoke(event, backend="agy"), 0)
            self.invoke(data, backend="agy", environment={})
        self.assertEqual(output.getvalue().splitlines(), ["{}"] * (len(events) + 1))
        detach.assert_called_once_with()
        generate.assert_called_once_with({
            "hook_event_name": "UserPromptSubmit", "session_id": "main",
            "prompt": "認証を調べて", "transcript_path": "/session/transcript.jsonl",
        }, "agy")
        reserve, update = report.call_args_list
        self.assertEqual(update.args, ("w1:p2", reserve.args[1] + 1, "認証の調査"))
        self.assertEqual(update.kwargs["session_key"], "agy:main")

    def test_agy_session_start_and_synchronous_hook_do_not_wait_for_generation(self):
        data = {"hookEventName": "SessionStart", "conversationId": "one", "rootConversationId": "one", "lastUserInput": "調査"}
        tokens = {"summary": "作業名", summary.SESSION_TOKEN: "agy:one"}
        with contextlib.redirect_stdout(io.StringIO()), \
                patch.object(summary, "detach_summary", return_value=False) as detach, \
                patch.object(summary, "generate_title") as generate, patch.object(summary, "report") as report:
            self.invoke(data, backend="agy", tokens=tokens)
            self.invoke(dict(data, rootConversationId="parent"), backend="agy", tokens=tokens)
            report.assert_not_called()
            self.invoke(dict(data, conversationId="two", rootConversationId="two"), backend="agy", tokens=tokens)
            self.assertIsNone(report.call_args.args[2])
            self.assertEqual(report.call_args.kwargs["session_key"], "agy:two")
            self.invoke(dict(data, hookEventName="PreInvocation", invocationNum=0), backend="agy", tokens=tokens)
        self.assertEqual(report.call_count, 2)
        self.assertEqual(report.call_args.args[2], "作業名")
        detach.assert_called_once_with()
        generate.assert_not_called()

    def test_previous_summary_stays_visible_until_replacement_is_ready(self):
        with patch.object(summary, "report") as report:
            def generate(*args):
                self.assertEqual(report.call_count, 1)
                self.assertEqual(report.call_args.args[2], "前の作業要約")
                return "新しい作業要約"

            with patch.object(summary, "generate_title", side_effect=generate):
                self.invoke({"hook_event_name": "UserPromptSubmit", "prompt": "次の作業"}, tokens={"summary": "前の作業要約"})
        self.assertEqual(report.call_args.args[2], "新しい作業要約")

    def test_failed_generation_keeps_the_previous_summary(self):
        with patch.object(summary, "report") as report, patch.object(summary, "generate_title", side_effect=subprocess.TimeoutExpired("codex", 45)), patch.object(sys, "stderr", io.StringIO()):
            self.invoke({"hook_event_name": "UserPromptSubmit", "prompt": "次の作業"}, tokens={"summary": "前の作業要約"})
        self.assertEqual(report.call_count, 1)
        self.assertEqual(report.call_args.args[2], "前の作業要約")

    def test_short_and_empty_summaries_always_reserve_two_rows(self):
        for title in (None, "短い要約"):
            with self.subTest(title=title), patch.object(subprocess, "run") as run:
                summary.report("w1:p2", 123, title)
                command = run.call_args.args[0]
                tokens = reported_tokens(command)
                self.assertEqual(tokens["summary_line1"], title or summary.BLANK_LINE)
                self.assertEqual(tokens["summary_line2"], summary.BLANK_LINE)
                self.assertTrue(tokens["summary_line2"].strip())
                self.assertNotIn("--ttl-ms", command)

    def test_empty_summary_clears_the_title_and_owner_but_keeps_both_rows(self):
        with patch.dict(os.environ, {"HERDR_BIN_PATH": "/test/herdr"}), patch.object(subprocess, "run") as run:
            summary.report("w1:p2", 123)
        self.assertEqual(run.call_args.args[0], [
            "/test/herdr", "pane", "report-metadata", "w1:p2",
            "--source", summary.SOURCE, "--seq", "123",
            "--clear-token", "summary", "--clear-token", summary.SESSION_TOKEN,
            "--token", "summary_line1=" + summary.BLANK_LINE,
            "--token", "summary_line2=" + summary.BLANK_LINE,
        ])

    def test_no_work_outside_herdr_or_for_subagents(self):
        with patch.object(summary, "report") as report, patch.object(summary, "generate_title") as generate:
            self.invoke({"hook_event_name": "UserPromptSubmit", "prompt": "test"}, environment={})
            self.invoke({"hook_event_name": "UserPromptSubmit", "prompt": "test", "agent_id": "child"})
        report.assert_not_called()
        generate.assert_not_called()

    def test_session_end_leaves_even_a_replacement_sessions_summary_untouched(self):
        for backend in ("codex", "claude"):
            with self.subTest(backend=backend), patch.object(summary, "report") as report, patch.object(summary, "generate_title") as generate:
                self.invoke(
                    {"hook_event_name": "SessionEnd", "session_id": "old", "reason": "other"},
                    backend=backend, tokens={"summary": "現在の要約", summary.SESSION_TOKEN: f"{backend}:new"},
                )
            report.assert_not_called()
            generate.assert_not_called()

    def test_session_start_preserves_the_same_task_and_clears_new_sessions(self):
        cases = [
            # source, previous session, current session, keep title
            ("resume", "same", "same", True),
            ("compact", "same", "same", True),
            ("compact", "old", "new", True),
            ("startup", "same", "same", True),
            ("resume", None, "same", True),  # Upgrade from the old hook.
            (None, None, "same", True),
            ("resume", "old", "new", False),
            ("startup", "old", "new", False),
            ("startup", None, "new", False),
            ("clear", "same", "same", False),
            ("fork", "old", "new", False),
            ("fork", None, "new", False),
        ]
        for backend in ("codex", "claude"):
            for source, previous, current, keep in cases:
                with self.subTest(backend=backend, source=source, previous=previous, current=current), patch.object(summary, "report") as report, patch.object(summary, "generate_title") as generate:
                    tokens = {"summary": "前の作業要約"}
                    if previous:
                        tokens[summary.SESSION_TOKEN] = f"{backend}:{previous}"
                    self.invoke(
                        {"hook_event_name": "SessionStart", "source": source, "session_id": current},
                        backend=backend, tokens=tokens,
                    )
                if keep and previous == current:
                    report.assert_not_called()
                else:
                    report.assert_called_once()
                    self.assertEqual(report.call_args.args[2], "前の作業要約" if keep else None)
                    self.assertEqual(report.call_args.kwargs["session_key"], f"{backend}:{current}")
                generate.assert_not_called()

    def test_compaction_does_not_supersede_an_in_flight_prompt_summary(self):
        tokens = {"summary": "前の作業要約", summary.SESSION_TOKEN: "codex:same"}

        def generate(*args):
            self.invoke(
                {"hook_event_name": "SessionStart", "source": "compact", "session_id": "same"},
                tokens=tokens,
            )
            return "新しい作業要約"

        with patch.object(summary, "report") as report, patch.object(summary, "generate_title", side_effect=generate):
            self.invoke(
                {"hook_event_name": "UserPromptSubmit", "session_id": "same", "prompt": "作業を続けて"},
                tokens=tokens,
            )
        reserve, update = report.call_args_list
        self.assertEqual(reserve.args[2], "前の作業要約")
        self.assertEqual(update.args, ("w1:p2", reserve.args[1] + 1, "新しい作業要約"))
        self.assertEqual(update.kwargs["session_key"], "codex:same")

    def test_prompt_clears_another_sessions_title_even_if_generation_fails(self):
        # SessionStart can fail to identify a daemon-hosted pane; the first
        # prompt still must not retain the previous session's title on failure.
        for owner in ("codex:old", "claude:new"):
            with self.subTest(owner=owner), patch.object(summary, "report") as report, patch.object(summary, "generate_title", side_effect=subprocess.TimeoutExpired("codex", 45)), patch.object(sys, "stderr", io.StringIO()):
                self.invoke(
                    {"hook_event_name": "UserPromptSubmit", "session_id": "new", "prompt": "次の作業"},
                    tokens={"summary": "別の作業要約", summary.SESSION_TOKEN: owner},
                )
            report.assert_called_once()
            self.assertIsNone(report.call_args.args[2])
            self.assertEqual(report.call_args.kwargs["session_key"], "codex:new")

    def test_reports_keep_session_identity_with_the_title_and_blank_rows(self):
        for title in (None, "作業要約"):
            with self.subTest(title=title), patch.object(subprocess, "run") as run:
                summary.report("w1:p2", 123, title, session_key="codex:session-1")
            command = run.call_args.args[0]
            tokens = reported_tokens(command)
            self.assertEqual(tokens[summary.SESSION_TOKEN], "codex:session-1")
            self.assertEqual(tokens["summary_line1"], title or summary.BLANK_LINE)
            self.assertEqual(tokens["summary_line2"], summary.BLANK_LINE)
            self.assertNotIn("--ttl-ms", command)

    def test_failures_do_not_block_the_agent(self):
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("codex", 45), subprocess.CalledProcessError(1, "codex")):
            with self.subTest(error=type(error).__name__), patch.object(summary, "report"), patch.object(summary, "generate_title", side_effect=error), patch.object(sys, "stderr", io.StringIO()):
                self.assertEqual(self.invoke({"hook_event_name": "UserPromptSubmit", "prompt": "test"}), 0)

    def test_unavailable_server_skips_the_llm(self):
        with patch.object(summary, "report", side_effect=FileNotFoundError()), patch.object(summary, "generate_title") as generate, patch.object(sys, "stderr", io.StringIO()):
            self.assertEqual(self.invoke({"hook_event_name": "UserPromptSubmit", "prompt": "test"}), 0)
        generate.assert_not_called()

    def test_ignores_invalid_or_irrelevant_payloads(self):
        with patch.object(summary, "report") as report:
            for payload in ([], None, {"hook_event_name": "Stop"}, {"hook_event_name": "UserPromptSubmit", "prompt": " "}):
                self.invoke(payload)
        report.assert_not_called()

    def test_history_excludes_tools_system_messages_and_subagents(self):
        cases = {
            "agy": [
                {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "<USER_REQUEST>\n認証の調査\n</USER_REQUEST>\n<ADDITIONAL_METADATA>private</ADDITIONAL_METADATA>"},
                {"type": "USER_INPUT", "source": "SYSTEM", "content": "<USER_REQUEST>injected</USER_REQUEST>"},
                {"type": "GENERIC", "source": "MODEL", "content": "<USER_REQUEST>tool result</USER_REQUEST>"},
                {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "<USER_REQUEST>truncated"},
            ],
            "codex": [
                {"type": "event_msg", "payload": {"type": "user_message", "message": "認証の調査"}},
                {"type": "response_item", "payload": {"role": "user", "content": "system context"}},
                {"type": "event_msg", "payload": {"type": "agent_message", "message": "tool context"}},
            ],
            "claude": [
                {"type": "user", "message": {"content": [{"type": "text", "text": "認証の調査"}]}},
                {"type": "user", "isSidechain": True, "message": {"content": "subagent task"}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "content": "tool context"}]}},
                {"type": "user", "isMeta": True, "message": {"content": "system context"}},
            ],
        }
        for backend, entries in cases.items():
            with self.subTest(backend=backend), tempfile.TemporaryDirectory() as directory:
                transcript = Path(directory) / "session.jsonl"
                transcript.write_text("invalid\n" + "\n".join(json.dumps(entry) for entry in entries))
                payload = {"transcript_path": str(transcript), "prompt": "それで進めて"}
                self.assertEqual(summary.request_history(payload, backend), {"initial_request": "認証の調査", "recent_requests": ["それで進めて"]})

    def test_large_requests_are_bounded_and_missing_history_is_optional(self):
        requests = summary.request_history({"transcript_path": "/nonexistent", "prompt": "あ" * 5000}, "codex")
        self.assertEqual(requests, {"initial_request": "あ" * summary.MAX_INPUT, "recent_requests": []})

    def test_opening_request_survives_long_sessions_and_recent_followups(self):
        for backend in ("codex", "claude"):
            def row(text):
                if backend == "codex":
                    return json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": text}})
                return json.dumps({"type": "user", "message": {"content": text}})

            with self.subTest(backend=backend), tempfile.TemporaryDirectory() as directory:
                transcript = Path(directory) / "session.jsonl"
                # The opening must remain available even outside the tail buffer.
                transcript.write_text("\n".join([row("herdrの日本語作業要約を自動化したい"), json.dumps({"type": "assistant", "padding": "x" * 300000}), row("古い中間の依頼"), row("表示を調整して"), row("commitして"), row("コードを説明して")]))
                history = summary.request_history({"transcript_path": str(transcript), "prompt": "pushして"}, backend)
                self.assertEqual(history["initial_request"], "herdrの日本語作業要約を自動化したい")
                self.assertEqual(history["recent_requests"], ["commitして", "コードを説明して", "pushして"])

    def test_opening_and_new_requests_share_the_existing_input_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            transcript = Path(directory) / "session.jsonl"
            transcript.write_text(json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "最" * 5000}}))
            history = summary.request_history({"transcript_path": str(transcript), "prompt": "新" * 5000}, "codex")
        self.assertEqual(history["initial_request"], "最" * 1000)
        self.assertEqual(history["recent_requests"], ["新" * 1000])

    def test_opening_is_not_duplicated_on_the_first_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            transcript = Path(directory) / "session.jsonl"
            transcript.write_text(json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "要約機能を作って"}}))
            history = summary.request_history({"transcript_path": str(transcript), "prompt": "要約機能を作って"}, "codex")
        self.assertEqual(history, {"initial_request": "要約機能を作って", "recent_requests": []})

    def test_codex_wire_transcript_excludes_setup_and_reads_real_requests(self):
        def wire(*texts):
            return {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text} for text in texts]}}

        entries = [
            wire("# AGENTS.md instructions\nInjected settings", "<environment_context>cwd</environment_context>"),
            wire("herdrで日本語要約を自動表示したい"),
            wire("表示を2行にして"),
            wire("<subagent_notification>Background result</subagent_notification>"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            transcript = Path(directory) / "session.jsonl"
            transcript.write_text("\n".join(json.dumps(entry) for entry in entries))
            history = summary.request_history({"transcript_path": str(transcript), "prompt": "pushして"}, "codex")
        self.assertEqual(history, {"initial_request": "herdrで日本語要約を自動表示したい", "recent_requests": ["表示を2行にして", "pushして"]})

    def test_codex_event_and_wire_copies_do_not_duplicate_recent_requests(self):
        entries = []
        for text in ("要約を自動化したい", "表示を2行にして", "commitして"):
            entries.extend([
                {"type": "event_msg", "payload": {"type": "user_message", "message": text}},
                {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}},
            ])
        with tempfile.TemporaryDirectory() as directory:
            transcript = Path(directory) / "session.jsonl"
            transcript.write_text("\n".join(json.dumps(entry) for entry in entries))
            history = summary.request_history({"transcript_path": str(transcript), "prompt": "pushして"}, "codex")
        self.assertEqual(history, {"initial_request": "要約を自動化したい", "recent_requests": ["表示を2行にして", "commitして", "pushして"]})

    def test_title_has_no_controls_and_fits_a_japanese_sidebar(self):
        self.assertEqual(summary.normalize_title('\n「認証エラーの調査」\x00\n説明'), "認証エラーの調査")
        self.assertEqual(summary.normalize_title("あ" * 30), "あ" * 20)
        self.assertEqual(summary.normalize_title("\n\x00"), "")

    def test_twenty_japanese_characters_keep_the_final_character(self):
        title = "エージェントの作業目的を日本語で要約表示"
        self.assertEqual(summary.normalize_title(title), title)
        self.assertEqual(summary.split_title(title), ["エージェントの作業目", "的を日本語で要約表示"])

    def test_forty_ascii_columns_fit_without_a_reserved_margin(self):
        title = "a" * 40
        self.assertEqual(summary.normalize_title(title), title)
        self.assertEqual(summary.split_title(title), ["a" * 20, "a" * 20])

    def test_mixed_width_overflow_is_limited_by_actual_line_boundaries(self):
        # The first row uses 19 columns; the next wide character wraps.
        title = "a" + "あ" * 19 + "b"
        normalized = summary.normalize_title(title)
        self.assertEqual(normalized, "a" + "あ" * 19)
        self.assertEqual(summary.split_title(title), ["a" + "あ" * 9, "あ" * 10])
        self.assertEqual("".join(summary.split_title(normalized)), normalized)

    def test_summary_wraps_into_two_lines_without_losing_text(self):
        for title in ("日本語要約hookの動作確認", "あ" * 20, "短い要約", "a" + "あ" * 19):
            first, second = summary.split_title(title)
            self.assertEqual(first + second, title)
            for line in (first, second):
                self.assertLessEqual(sum(2 if summary.unicodedata.east_asian_width(c) in "WF" else 1 for c in line), summary.LINE_WIDTH)

    def test_stale_pane_id_resolves_from_calling_process_not_focus(self):
        missing = subprocess.CalledProcessError(1, "herdr", stderr='{"error":{"code":"pane_not_found"}}')
        replies = [
            missing,
            {"agents": [{"agent": "codex", "pane_id": "w2:p1"}, {"agent": "codex", "pane_id": "w2:p2"}]},
            {"process_info": {"foreground_processes": [{"pid": 200, "argv": ["codex"]}]}},
            {"process_info": {"foreground_processes": [{"pid": 999, "argv": ["codex"]}]}},
        ]
        with patch.dict(os.environ, {"HERDR_PANE_ID": "old:p1"}), patch.object(os, "getpid", return_value=300), patch.object(summary, "herdr_json", side_effect=replies), patch.object(subprocess, "run", return_value=subprocess.CompletedProcess("ps", 0, stdout="300 200\n200 1\n1 0\n999 1\n")), patch.object(summary, "log_event"):
            self.assertEqual(summary.resolve_pane_id({}, "codex"), "w2:p1")

    def test_stale_pane_id_never_falls_back_to_an_unrelated_agent(self):
        missing = subprocess.CalledProcessError(1, "herdr", stderr='{"error":{"code":"pane_not_found"}}')
        replies = [missing, {"agents": [{"agent": "codex", "pane_id": "w2:p1"}]}, {"process_info": {"foreground_processes": [{"pid": 999, "argv": ["codex"]}]}}]
        with patch.dict(os.environ, {"HERDR_PANE_ID": "old:p1"}), patch.object(os, "getpid", return_value=300), patch.object(summary, "herdr_json", side_effect=replies), patch.object(subprocess, "run", return_value=subprocess.CompletedProcess("ps", 0, stdout="300 1\n1 0\n999 1\n")):
            with self.assertRaises(ValueError):
                summary.resolve_pane_id({}, "codex")

    def test_agy_does_not_trust_a_shared_servers_inherited_pane(self):
        replies = [
            {"pane": {"pane_id": "wrong:p1"}},
            {"agents": [{"agent": "agy", "pane_id": "wrong:p1"}, {"agent": "agy", "pane_id": "right:p2"}]},
            {"process_info": {"foreground_processes": [{"pid": 10, "argv": ["agy"]}]}},
            {"process_info": {"foreground_processes": [{"pid": 11, "argv": ["agy", "--conversation=task"]}]}},
        ]
        with patch.dict(os.environ, {"HERDR_PANE_ID": "wrong:p1"}), patch.object(summary, "log_event"), \
                patch.object(summary, "ancestor_pids", return_value=[300]), patch.object(summary, "herdr_json", side_effect=replies):
            self.assertEqual(summary.resolve_pane_id({"session_id": "task"}, "agy"), "right:p2")

    def test_new_codex_session_matches_its_native_name_in_the_same_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "state_5.sqlite"
            with summary.sqlite3.connect(database) as connection:
                connection.execute("CREATE TABLE threads (id TEXT, name TEXT, cwd TEXT)")
                connection.execute("INSERT INTO threads VALUES (?, ?, ?)", ("fresh-session", "公式情報収集の改善", "/project/sample"))
            connection.close()
            agents = [
                {"agent": "codex", "pane_id": "sample:p1", "terminal_title_stripped": "別の作業 | sample", "cwd": "/project/sample"},
                {"agent": "codex", "pane_id": "sample:p2", "terminal_title_stripped": "公式情報収集の改善 | sample", "cwd": "/project/sample"},
                {"agent": "codex", "pane_id": "other:p1", "terminal_title_stripped": "公式情報収集の改善 | other", "cwd": "/project/other"},
                {"agent": "codex", "pane_id": "sample:p3", "terminal_title_stripped": "公式情報収集の改善追加 | sample", "cwd": "/project/sample"},
            ]
            with patch.dict(os.environ, {"CODEX_HOME": directory}):
                self.assertEqual(summary.codex_named_panes({"session_id": "fresh-session"}, agents), {"sample:p2"})

    def test_first_prompt_waits_for_its_native_title(self):
        missing = subprocess.CalledProcessError(1, "herdr", stderr='{"error":{"code":"pane_not_found"}}')
        agents = {"agents": [{"agent": "codex", "pane_id": "sample:p2"}]}
        replies = [missing, agents, {"process_info": {"foreground_processes": [{"pid": 999, "argv": ["codex"]}]}}, agents]
        with patch.dict(os.environ, {"HERDR_PANE_ID": "old:p1"}), patch.object(os, "getpid", return_value=300), patch.object(summary, "herdr_json", side_effect=replies), patch.object(subprocess, "run", return_value=subprocess.CompletedProcess("ps", 0, stdout="300 1\n1 0\n999 1\n")), patch.object(summary, "codex_named_panes", side_effect=[set(), {"sample:p2"}]), patch.object(summary.time, "sleep") as sleep, patch.object(summary, "log_event"):
            self.assertEqual(summary.resolve_pane_id({"session_id": "fresh-session", "hook_event_name": "UserPromptSubmit"}, "codex"), "sample:p2")
        sleep.assert_called_once_with(0.2)

    def test_valid_but_unrelated_inherited_pane_id_does_not_win(self):
        replies = [{"pane": {"pane_id": "wrong:p1"}}, {"agents": []}]
        with patch.dict(os.environ, {"HERDR_PANE_ID": "wrong:p1"}), patch.object(summary, "herdr_json", side_effect=replies), patch.object(subprocess, "run", return_value=subprocess.CompletedProcess("ps", 0, stdout="")), patch.object(summary, "codex_named_panes", return_value={"sample:p2"}), patch.object(summary, "log_event"):
            self.assertEqual(summary.resolve_pane_id({"session_id": "fresh-session"}, "codex"), "sample:p2")

    def test_ambiguous_native_titles_are_never_assigned_to_a_pane(self):
        replies = [{"pane": {}}, {"agents": []}]
        with patch.dict(os.environ, {"HERDR_PANE_ID": "old:p1"}), patch.object(summary, "herdr_json", side_effect=replies), patch.object(subprocess, "run", return_value=subprocess.CompletedProcess("ps", 0, stdout="")), patch.object(summary, "codex_named_panes", return_value={"sample:p1", "sample:p2"}):
            with self.assertRaises(ValueError):
                summary.resolve_pane_id({"session_id": "fresh-session"}, "codex")

    def test_missing_codex_session_metadata_is_a_safe_no_match(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"CODEX_HOME": directory}):
            self.assertEqual(summary.codex_named_panes({"session_id": "unknown-session"}, []), set())

    def test_generators_keep_auth_but_disable_recursive_hooks_and_tools(self):
        for backend in ("codex", "claude", "agy"):
            def run(command, **kwargs):
                self.assertNotIn("HERDR_ENV", kwargs["env"])
                self.assertNotIn("CLAUDECODE", kwargs["env"])
                self.assertEqual(kwargs["env"]["CODEX_HOME"], "/tmp/existing-codex-home")
                self.assertLessEqual(kwargs["timeout"], 45)
                self.assertEqual(command[:2], ["codex", "exec"])
                self.assertIn("--ignore-user-config", command)
                self.assertIn("hooks", command)
                self.assertIn("shell_tool", command)
                Path(command[command.index("--output-last-message") + 1]).write_text("認証の調査")
                return subprocess.CompletedProcess(command, 0, stdout="認証の調査")

            with self.subTest(backend=backend), patch.dict(os.environ, {"HERDR_ENV": "1", "CLAUDECODE": "1", "CODEX_HOME": "/tmp/existing-codex-home"}), patch.object(subprocess, "run", side_effect=run):
                self.assertEqual(summary.generate_title({"prompt": "認証を調べて"}, backend), "認証の調査")


if __name__ == "__main__":
    unittest.main()
