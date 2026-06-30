"""Unit tests for the safety sandbox."""

from src.agent.safety import SafetyGuard


def test_classify_auto_tool():
    """Auto tools should return 'auto'."""
    guard = SafetyGuard()
    assert guard.classify("read_file", {"path": "~/Desktop/test.txt"}) == "auto"
    assert guard.classify("screenshot", {}) == "auto"
    assert guard.classify("get_system_info", {}) == "auto"


def test_classify_confirm_tool():
    """Confirm tools should return 'confirm'."""
    guard = SafetyGuard()
    assert guard.classify("write_file", {"path": "~/Desktop/test.txt"}) == "confirm"
    assert guard.classify("run_shell", {"command": "echo hello"}) == "confirm"
    assert guard.classify("delete_file", {"path": "~/Desktop/test.txt"}) == "confirm"


def test_classify_unknown_tool():
    """Unknown tools should be blocked."""
    guard = SafetyGuard()
    assert guard.classify("evil_tool", {}) == "blocked"


def test_classify_blocked_path():
    """Paths in system directories should be blocked."""
    guard = SafetyGuard()
    assert guard.classify("write_file", {"path": "C:/Windows/System32/test.dll"}) == "blocked"
    assert guard.classify("read_file", {"path": "C:/Program Files/secret.txt"}) == "blocked"


def test_validate_dangerous_command():
    """Dangerous shell commands should fail validation."""
    guard = SafetyGuard()
    ok, reason = guard.validate("run_shell", {"command": "rm -rf /"})
    assert ok is False
    assert "危险" in reason


def test_validate_safe_command():
    """Safe shell commands should pass validation."""
    guard = SafetyGuard()
    ok, reason = guard.validate("run_shell", {"command": "dir"})
    assert ok is True
