"""Tests for zero-token ADB lockscreen polling before StartGate."""

from __future__ import annotations

import math
import time

import pytest
from typer.testing import CliRunner

from handqa import cli, screen_gate
from handqa.screen_gate import (
    HEADS_UP_KEY,
    INVERSION_KEY,
    STAY_KEY,
    STOP_TAG,
    TIMEOUT_KEY,
    UNLOCK_BODY,
    UNLOCK_TAG,
    UNLOCK_TITLE,
    ScreenGate,
    wait_for_unlock,
)


class _UnlockShell:
    def __init__(self, window_responses: list[str], foreground_pkg: str = "bitpit.launcher") -> None:
        self._window_responses = list(window_responses)
        self._window_idx = 0
        self.foreground_pkg = foreground_pkg
        self.values = {
            ("secure", INVERSION_KEY): "0",
            ("global", HEADS_UP_KEY): "1",
            ("system", TIMEOUT_KEY): "120000",
            ("global", STAY_KEY): "0",
            ("secure", "default_input_method"): "rocks.pkb.plektra.djb/.IME",
        }
        self.slept: list[float] = []
        self.posted: list[tuple[str, str, str, str]] = []
        self.snoozed_tags: list[str] = []
        self.unsnoozed: list[str] = []
        self.snoozed_lines: list[str] = []
        self.stay_commands: list[str] = []

    def __call__(self, args):
        if args[:2] == ["settings", "get"]:
            return self.values[(args[2], args[3])] + "\n"
        if args[:2] == ["settings", "put"]:
            self.values[(args[2], args[3])] = args[4]
            return ""
        if args[:2] == ["dumpsys", "activity"]:
            return f"topResumedActivity=ActivityRecord{{x u0 {self.foreground_pkg}/.Main t1}}\n"
        if args[:2] == ["dumpsys", "window"]:
            idx = min(self._window_idx, len(self._window_responses) - 1)
            self._window_idx += 1
            return self._window_responses[idx]
        if args[:3] == ["cmd", "notification", "post"]:
            self.posted.append((args[4], args[5], args[6], self.values[("global", HEADS_UP_KEY)]))
            return ""
        if args[:3] == ["cmd", "notification", "list"]:
            seen = {tag for _t, tag, _b, _hu in self.posted}
            seen.add(STOP_TAG)
            return "\n".join(f"0|com.android.shell|7|{tag}|2000" for tag in sorted(seen)) + "\n"
        if args[:3] == ["cmd", "notification", "snooze"]:
            row = args[-1].strip()
            parts = row.split("|")
            if len(parts) >= 4:
                self.snoozed_tags.append(parts[3].strip())
            snoozed_entry = f"{row} snoozed, time=1 context=null"
            if snoozed_entry not in self.snoozed_lines:
                self.snoozed_lines.append(snoozed_entry)
            return ""
        if args[:3] == ["cmd", "notification", "snoozed"]:
            return "".join(f"{line}\n" for line in self.snoozed_lines)
        if args[:3] == ["cmd", "notification", "unsnooze"]:
            self.unsnoozed.append(args[3])
            self.snoozed_lines = [line for line in self.snoozed_lines if args[3] not in line]
            return ""
        if args[:2] == ["cmd", "statusbar"]:
            return ""
        if args[:3] == ["svc", "power", "stayon"]:
            self.stay_commands.append(args[3])
            self.values[("global", STAY_KEY)] = "7" if args[3] == "true" else "0"
            return ""
        if args[:2] in (["input", "keyevent"], ["wm", "dismiss-keyguard"]):
            return ""
        if args[:2] == ["sh", "-c"]:
            cmd = args[2]
            prefix = f"settings put secure {INVERSION_KEY} "
            if cmd.startswith(prefix):
                state = cmd[len(prefix) :].split(";", 1)[0].strip()
                self.values[("secure", INVERSION_KEY)] = state
                return state + "\n"
            return ""
        raise AssertionError(args)


def test_wait_for_unlock_already_unlocked_skips_notifications_and_sleep():
    shell = _UnlockShell(["mDreamingLockscreen=false\nisKeyguardShowing=false\nmShowingLockscreen=false\n"])
    locked_calls = 0

    def on_locked() -> None:
        nonlocal locked_calls
        locked_calls += 1

    waited = wait_for_unlock(
        "SERIAL",
        timeout_s=900.0,
        poll_s=2.0,
        shell=shell,
        sleep=shell.slept.append,
        on_locked=on_locked,
    )
    assert waited is False
    assert shell.slept == []
    assert shell.posted == []
    assert shell.snoozed_tags == []
    assert locked_calls == 0


def test_screen_gate_locked_zero_wait_fails_fast():
    shell = _UnlockShell(["isKeyguardShowing=true\n"])
    gate = ScreenGate("SERIAL", shell=shell, sleep=shell.slept.append)
    with pytest.raises(RuntimeError, match="Unlock the phone once. The harness will not enter a PIN."):
        with gate:
            pass
    assert shell.slept == []
    assert shell.posted == []
    assert shell.stay_commands == []
    assert shell.values[("global", HEADS_UP_KEY)] == "1"
    assert shell.values[("system", TIMEOUT_KEY)] == "120000"
    assert shell.values[("global", STAY_KEY)] == "0"


def test_screen_gate_polls_until_unlocked_without_resurrecting_card():
    shell = _UnlockShell(
        [
            "isKeyguardShowing=true\n",
            "mDreamingLockscreen=true\n",
            "mShowingLockscreen=true\n",
            "mDreamingLockscreen=false\nisKeyguardShowing=false\nmShowingLockscreen=false\n",
        ]
    )
    shell.snoozed_lines = [f"0|com.android.shell|9|{UNLOCK_TAG}|2000 snoozed, time=1 context=null"]
    locked_calls = 0

    def on_locked() -> None:
        nonlocal locked_calls
        locked_calls += 1

    gate = ScreenGate(
        "SERIAL",
        shell=shell,
        sleep=shell.slept.append,
        wait_unlock_s=30.0,
        unlock_poll_s=2.0,
        on_locked=on_locked,
    )
    with gate:
        assert locked_calls == 1
        assert shell.slept == [2.0, 2.0, 2.0]
        assert shell.unsnoozed == [f"0|com.android.shell|9|{UNLOCK_TAG}|2000"]
        assert (UNLOCK_TITLE, UNLOCK_TAG, UNLOCK_BODY, "1") in shell.posted
        assert UNLOCK_TAG in shell.snoozed_tags
    assert STOP_TAG in shell.snoozed_tags


def test_screen_gate_unlock_timeout_leaves_settings_untouched():
    shell = _UnlockShell(["isKeyguardShowing=true\n"])
    gate = ScreenGate(
        "SERIAL",
        shell=shell,
        sleep=shell.slept.append,
        wait_unlock_s=4.0,
        unlock_poll_s=2.0,
    )
    with pytest.raises(RuntimeError, match="Unlock the phone once. The harness will not enter a PIN."):
        with gate:
            pass
    assert shell.slept == [2.0, 2.0]
    assert UNLOCK_TAG in shell.snoozed_tags
    assert shell.values[("global", HEADS_UP_KEY)] == "1"
    assert shell.values[("system", TIMEOUT_KEY)] == "120000"
    assert shell.values[("global", STAY_KEY)] == "0"
    assert shell.stay_commands == []


def test_screen_gate_interrupt_during_unlock_or_countdown_restores_settings():
    unlock_shell = _UnlockShell(["isKeyguardShowing=true\n"])

    def interrupt_unlock(seconds: float) -> None:
        unlock_shell.slept.append(seconds)
        raise KeyboardInterrupt

    gate_unlock = ScreenGate(
        "SERIAL",
        shell=unlock_shell,
        sleep=interrupt_unlock,
        wait_unlock_s=30.0,
        unlock_poll_s=2.0,
    )
    with pytest.raises(KeyboardInterrupt):
        with gate_unlock:
            pass
    assert UNLOCK_TAG in unlock_shell.snoozed_tags
    assert unlock_shell.stay_commands == []
    assert unlock_shell.values[("global", HEADS_UP_KEY)] == "1"
    assert unlock_shell.values[("system", TIMEOUT_KEY)] == "120000"
    assert unlock_shell.values[("global", STAY_KEY)] == "0"

    gate_shell = _UnlockShell(
        ["mDreamingLockscreen=false\nisKeyguardShowing=false\nmShowingLockscreen=false\n"],
        foreground_pkg="com.android.chrome",
    )

    def interrupt_countdown(seconds: float) -> None:
        gate_shell.slept.append(seconds)
        raise KeyboardInterrupt

    gate_active = ScreenGate("SERIAL", shell=gate_shell, sleep=interrupt_countdown, countdown_s=10)
    with pytest.raises(KeyboardInterrupt):
        with gate_active:
            pass
    assert gate_shell.values[("global", HEADS_UP_KEY)] == "1"
    assert gate_shell.values[("system", TIMEOUT_KEY)] == "120000"
    assert gate_shell.values[("global", STAY_KEY)] == "0"
    assert gate_shell.stay_commands == ["true", "false"]


def test_wait_for_unlock_rejects_non_finite_or_non_positive_inputs(monkeypatch):
    shell = _UnlockShell(["isKeyguardShowing=true\n"])
    for bad_poll in (0.0, -1.0, float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="poll_s"):
            wait_for_unlock("SERIAL", poll_s=bad_poll, shell=shell)
    for bad_timeout in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="timeout_s"):
            wait_for_unlock("SERIAL", timeout_s=bad_timeout, shell=shell)

    monkeypatch.setattr(cli, "require_serial", lambda: "198.51.100.42:5555")
    res_nan = CliRunner().invoke(cli.app, ["wait-unlock", "--timeout", "nan"])
    assert res_nan.exit_code == 2
    assert math.isnan(float("nan")) and "timeout_s" in res_nan.output


def test_cli_wait_unlock_succeeds_after_poll_and_fails_on_timeout(monkeypatch):
    monkeypatch.setattr(cli, "require_serial", lambda: "198.51.100.42:5555")
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    shell_ok = _UnlockShell(["isKeyguardShowing=true\n", "isKeyguardShowing=false\n"])
    monkeypatch.setattr(screen_gate, "adb_shell", lambda _serial, args: shell_ok(args))
    res_ok = CliRunner().invoke(cli.app, ["wait-unlock", "--timeout", "5", "--poll", "1"])
    assert res_ok.exit_code == 0, res_ok.output
    assert "unlocked (after wait)" in res_ok.output

    shell_timeout = _UnlockShell(["isKeyguardShowing=true\n"])
    monkeypatch.setattr(screen_gate, "adb_shell", lambda _serial, args: shell_timeout(args))
    res_timeout = CliRunner().invoke(cli.app, ["wait-unlock", "--timeout", "2", "--poll", "1"])
    assert res_timeout.exit_code == 2
    assert "Unlock the phone once" in res_timeout.output
