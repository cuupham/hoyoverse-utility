"""Tests cho logger.py - Structured logging, trace_id, multiline, elapsed"""

import logging
import time
from unittest.mock import patch

from src.logger import (
    CiFormatter,
    ExecutionContext,
    ForceFlushStreamHandler,
    _build_formatter,
    execution_context,
    log_error,
    log_message,
)


class TestForceFlushStreamHandler:
    def test_flush_called_after_emit(self):
        """Handler phải flush sau mỗi emit (có thể nhiều lần do super().emit cũng flush)"""
        handler = ForceFlushStreamHandler()
        record = logging.LogRecord("test", logging.INFO, "", 0, "msg", (), None)
        with patch.object(handler, "flush") as mock_flush:
            handler.emit(record)
            assert mock_flush.call_count >= 1


class TestExecutionContext:
    def test_singleton_pattern(self):
        """Chỉ 1 instance duy nhất"""
        ctx1 = ExecutionContext()
        ctx2 = ExecutionContext()
        assert ctx1 is ctx2

    def test_has_trace_id(self):
        """trace_id phải là 8 hex chars"""
        assert len(execution_context.trace_id) == 8
        assert all(c in "0123456789abcdef" for c in execution_context.trace_id)

    def test_elapsed_seconds(self):
        """elapsed_seconds tăng theo thời gian"""
        t1 = execution_context.elapsed_seconds
        time.sleep(0.05)
        t2 = execution_context.elapsed_seconds
        assert t2 > t1

    def test_reset_timer(self):
        """reset_timer() resets start_time, elapsed_seconds giảm về ~0"""
        time.sleep(0.05)
        before_reset = execution_context.elapsed_seconds
        execution_context.reset_timer()
        after_reset = execution_context.elapsed_seconds
        assert after_reset < before_reset
        assert after_reset < 0.1

    def test_uses_named_logger(self):
        """Logger phải dùng named logger 'hoyolab', không phải root"""
        named_logger = logging.getLogger("hoyolab")
        assert named_logger.propagate is False
        assert len(named_logger.handlers) >= 1
        assert isinstance(named_logger.handlers[0], ForceFlushStreamHandler)


class TestLogFunctions:
    def test_log_error_format(self):
        """log_error format: [account] message"""
        with patch("src.logger.logger") as mock_logger:
            log_error("ACC_2", "error occurred")
            mock_logger.error.assert_called_once_with("[ACC_2] error occurred")

    def test_log_print_empty(self):
        """log_message('') gọi logger.info với empty string"""
        with patch("src.logger.logger") as mock_logger:
            log_message()
            mock_logger.info.assert_called_once_with("")

    def test_log_print_single_line(self):
        """log_message single line"""
        with patch("src.logger.logger") as mock_logger:
            log_message("hello world")
            mock_logger.info.assert_called_once_with("hello world")

    def test_log_print_multiline_splits(self):
        """log_message multiline → mỗi dòng log riêng"""
        with patch("src.logger.logger") as mock_logger:
            log_message("line1\nline2\nline3")
            assert mock_logger.info.call_count == 3
            calls = [c[0][0] for c in mock_logger.info.call_args_list]
            assert calls == ["line1", "line2", "line3"]


class TestLogger:
    def test_log_error(self):
        """log_error ghi level ERROR"""
        from src.logger import log_error

        with patch("src.logger.logger") as mock_logger:
            log_error("ACC_1", "test error")
            mock_logger.error.assert_called_once()
            assert "ACC_1" in mock_logger.error.call_args[0][0]


class TestCiFormatter:
    @staticmethod
    def _record(level, message):
        return logging.LogRecord("test", level, "", 0, message, (), None)

    def test_info_is_bare_message(self):
        assert CiFormatter().format(self._record(logging.INFO, "hello")) == "hello"

    def test_error_becomes_annotation(self):
        record = self._record(logging.ERROR, "[ACC_1] boom")
        assert CiFormatter().format(record) == "::error::[ACC_1] boom"

    def test_annotation_escapes_workflow_command_characters(self):
        record = self._record(logging.ERROR, "100%\nnext\rline")
        assert CiFormatter().format(record) == "::error::100%25%0Anext%0Dline"

    def test_formatter_follows_github_actions_env(self, monkeypatch):
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
        assert isinstance(_build_formatter(), CiFormatter)
        monkeypatch.delenv("GITHUB_ACTIONS")
        assert not isinstance(_build_formatter(), CiFormatter)
