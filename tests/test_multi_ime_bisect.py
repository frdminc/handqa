"""Tests for per-trial multi-IME switching and external/alternate IME keyboard_state handling."""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError
from rich.console import Console

from handqa import screen_gate
from handqa.hitl_runner import ChordTrial, read_suite, run_chord_batch
from handqa.ledger import trial_key
from handqa.screen_gate import (
    HEADS_UP_KEY,
    INVERSION_KEY,
    STAY_KEY,
    STOP_TAG,
    TIMEOUT_KEY,
    KeyboardState,
    ScreenGate,
)


class _ImeShell:
    def __init__(self, initial_ime: str) -> None:
        self.values = {
            ("secure", INVERSION_KEY): "0",
            ("global", HEADS_UP_KEY): "1",
            ("system", TIMEOUT_KEY): "120000",
            ("global", STAY_KEY): "0",
            ("secure", "default_input_method"): initial_ime,
        }
        self.ime_calls: list[str] = []
        self.scripts: list[str] = []

    def __call__(self, args):
        if args[:2] == ["settings", "get"]:
            return self.values[(args[2], args[3])] + "\n"
        if args[:2] == ["settings", "put"]:
            self.values[(args[2], args[3])] = args[4]
            return ""
        if args[:2] == ["ime", "set"]:
            self.ime_calls.append(args[2])
            self.values[("secure", "default_input_method")] = args[2]
            return ""
        if args[:2] == ["dumpsys", "activity"]:
            return "topResumedActivity=ActivityRecord{x u0 bitpit.launcher/.Main t1}\n"
        if args[:2] == ["dumpsys", "window"]:
            return "mDreamingLockscreen=false\nisKeyguardShowing=false\nmShowingLockscreen=false\n"
        if args[:3] == ["cmd", "notification", "list"]:
            return f"0|com.android.shell|7|{STOP_TAG}|2000\n"
        if (
            args[:2] == ["cmd", "statusbar"]
            or args[:3] == ["cmd", "notification", "snooze"]
            or args[:3] == ["cmd", "notification", "snoozed"]
        ):
            return ""
        if args[:3] == ["svc", "power", "stayon"]:
            self.values[("global", STAY_KEY)] = "7" if args[3] == "true" else "0"
            return ""
        if args[:2] in (["input", "keyevent"], ["wm", "dismiss-keyguard"]) or args[:3] == [
            "cmd",
            "notification",
            "post",
        ]:
            return ""
        if args[:2] == ["sh", "-c"]:
            self.scripts.append(args[2])
            return ""
        raise AssertionError(args)


def test_read_suite_propagates_overrides_and_clears_ime(tmp_path: Path) -> None:
    suite_path = tmp_path / "bisect.yaml"
    suite_path.write_text(
        """
name: bisect
phases:
  - name: p1
    ime: " rocks.pkb.plektra.djb/.Plektra "
    verify_mode: confirm
    trials:
      - prompt: Step one
      - ime: com.google.android.inputmethod.latin/.LatinIME
        prompt: Step two
      - ime: null
        prompt: Step three
""",
        encoding="utf-8",
    )
    suite = read_suite(suite_path)
    assert [t.ime for t in suite.trials] == [
        "rocks.pkb.plektra.djb/.Plektra",
        "com.google.android.inputmethod.latin/.LatinIME",
        None,
    ]


def test_read_suite_and_trial_reject_invalid_ime_upfront(tmp_path: Path) -> None:
    for bad in ("not-a-component", "bad pkg/.Ime", "com.foo/.Ime;rm -rf /", "a/.Ime\nb/.Ime"):
        with pytest.raises(ValidationError, match="invalid IME component id"):
            ChordTrial(prompt="Test", verify_mode="confirm", ime=bad)
    assert ChordTrial(prompt="Test", verify_mode="confirm", ime="rocks.pkb.plektra.djb/.Plektra\n").ime == "rocks.pkb.plektra.djb/.Plektra"

    bad_suite = tmp_path / "bad.yaml"
    bad_suite.write_text(
        """
name: bad
phases:
  - name: p1
    ime: invalid_component
    verify_mode: confirm
    trials:
      - prompt: Step one
""",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError, match="invalid IME component id"):
        read_suite(bad_suite)


def test_screen_gate_set_ime_and_watcher_restore(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLEKTRA_QA_PACKAGE", "rocks.pkb.plektra.djb")
    shell = _ImeShell("rocks.pkb.plektra.djb/.Plektra")
    gate = ScreenGate("SERIAL", shell=shell, sleep=lambda _s: None)
    with gate:
        gate.set_ime("rocks.pkb.plektra.djb/.Plektra")
        assert shell.ime_calls == []
        gate.set_ime("com.google.android.inputmethod.latin/.LatinIME")
        assert shell.ime_calls == ["com.google.android.inputmethod.latin/.LatinIME"]
        watcher = gate._watcher_text()
        assert "ime set rocks.pkb.plektra.djb/.Plektra" in watcher
    assert shell.ime_calls[-1] == "rocks.pkb.plektra.djb/.Plektra"


def test_keyboard_state_fails_closed_for_unexpected_external_and_run_as_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLEKTRA_QA_PACKAGE", "rocks.pkb.plektra.djb")
    shell = _ImeShell("rocks.pkb.plektra.djb/.Plektra")

    def unexpected_gboard(args):
        if args[:2] == ["sh", "-c"]:
            return "mCurId=com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME\nmInputShown=false\n"
        return shell(args)

    gate = ScreenGate("SERIAL", shell=unexpected_gboard, sleep=lambda _s: None)
    with pytest.raises(RuntimeError, match="active IME is com.google.android.inputmethod.latin"):
        gate.keyboard_state()
    with pytest.raises(RuntimeError, match="external IME is only allowed"):
        gate.restore_keyboard("hidden", KeyboardState(None, "external", False))

    ext = gate.keyboard_state(allow_external=True)
    assert ext == KeyboardState(None, "external", False)
    assert gate.restore_keyboard("hidden", ext, allow_external=True) is ext

    # When set_ime switches to Gboard, keyboard_state allows that external package, then re-tightens on restore_default_ime.
    gate2 = ScreenGate("SERIAL", shell=unexpected_gboard, sleep=lambda _s: None)
    gate2.set_ime("com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME")
    ext2 = gate2.keyboard_state()
    assert ext2 == KeyboardState(None, "external", False)
    assert gate2.restore_keyboard("hidden", ext2) is ext2
    with pytest.raises(RuntimeError, match="external IME"):
        gate2.restore_keyboard("shown", ext2)
    gate2.restore_default_ime()
    with pytest.raises(RuntimeError, match="active IME is com.google.android.inputmethod.latin"):
        gate2.keyboard_state()

    # Alternate Plektra build returns its mode, and a failed `run-as` raises instead of degrading to "auto".
    qa_gate = ScreenGate(
        "SERIAL",
        shell=lambda _args: '<string name="software_keyboard_mode">auto</string>\nmCurId=rocks.pkb.plektra.qa/.Plektra\nmInputShown=false\n',
    )
    qa = qa_gate.keyboard_state()
    assert qa == KeyboardState(None, "auto", False)
    assert qa_gate.restore_keyboard("hidden", qa) is qa

    def failing_run_as(_args):
        raise RuntimeError("run-as failed: package not debuggable")

    fail_gate = ScreenGate("SERIAL", shell=failing_run_as)
    with pytest.raises(RuntimeError, match="run-as failed"):
        fail_gate.keyboard_state()


def test_set_ime_and_restore_safety_guards(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("PLEKTRA_QA_PACKAGE", "rocks.pkb.plektra.djb")
    shell = _ImeShell("rocks.pkb.plektra.djb/.Plektra")
    gate = ScreenGate("SERIAL", shell=shell, sleep=lambda _s: None)
    for bad in ("not-a-component", "bad pkg/.Ime", "com.foo/.Ime;rm -rf /", "no_slash.pkg", "com.foo/.Ime\nextra"):
        with pytest.raises(ValueError, match="invalid IME component id"):
            gate.set_ime(bad)
    assert shell.ime_calls == []

    gate._saved_ime = "com.foo/.Ime\n"
    assert "ime set" not in gate._watcher_text()
    gate._saved_ime = "evil;id/.Ime"
    assert "ime set" not in gate._watcher_text()

    # Active watcher (took_screen=True) refuses set_ime if saved_ime could not be read.
    gate.took_screen = True
    gate._saved_ime = None
    with pytest.raises(RuntimeError, match="without saved initial IME"):
        gate.set_ime("com.google.android.inputmethod.latin/.LatinIME")

    # _restore verifies IME read-back instead of silently trusting exit 0 from `ime set`.
    class _StickyImeShell(_ImeShell):
        def __call__(self, args):
            if args[:2] == ["ime", "set"] and args[2] == "rocks.pkb.plektra.djb/.Plektra":
                self.ime_calls.append(args[2])
                return ""  # exit 0 without switching back
            return super().__call__(args)

    sticky = _StickyImeShell("rocks.pkb.plektra.djb/.Plektra")
    gate2 = ScreenGate("SERIAL", shell=sticky, sleep=lambda _s: None)
    with gate2:
        gate2.set_ime("com.google.android.inputmethod.latin/.LatinIME")
    err = capsys.readouterr().err
    assert "QA could not verify that the original IME was restored" in err


def test_two_plektra_packages_watcher_restores_both_on_phone_stop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "KEYBOARD_JOURNAL",
        "KEYBOARD_LOCK",
        "AWAKE_PID",
        "AWAKE_SCRIPT",
        "AWAKE_RELEASE",
        "AWAKE_STOPPED",
        "AWAKE_NOTES",
    ):
        monkeypatch.setattr(screen_gate, name, str(tmp_path / name))
    monkeypatch.setenv("PLEKTRA_QA_PACKAGE", "rocks.pkb.plektra.djb")

    commands = tmp_path / "bin"
    commands.mkdir()
    djb_ov = tmp_path / "override.djb"
    qa_ov = tmp_path / "override.qa"
    djb_ov.write_text("force_hardware")
    qa_ov.write_text("absent")
    Path(screen_gate.AWAKE_PID).touch()

    def command(name: str, body: str) -> None:
        exe = commands / name
        exe.write_text("#!/bin/sh\n" + body)
        exe.chmod(0o755)

    command(
        "run-as",
        """
pkg="$1"
case "$pkg" in
    rocks.pkb.plektra.djb) value=$(cat "$DJB_OV") ;;
    rocks.pkb.plektra.qa) value=$(cat "$QA_OV") ;;
    *) exit 1 ;;
esac
[ "$value" = absent ] || printf '<string name="software_keyboard_mode_runtime_override">%s</string>\\n' "$value"
""",
    )
    command(
        "am",
        """
case "$1" in
    broadcast)
        target=${3%%/*}
        if [ "$target" = rocks.pkb.plektra.qa ]; then printf absent > "$QA_OV"; else printf absent > "$DJB_OV"; fi
        echo 'Broadcast completed: result=0, data="Temporary software-keyboard mode cleared"'
        ;;
    start)
        [ "$2" = -W ] && [ "$3" = -f ] && [ "$4" = 0x18800000 ] && [ "$7" = -n ] || exit 1
        target=${8%%/*}
        if [ "$target" = rocks.pkb.plektra.qa ]; then f="$QA_OV"; else f="$DJB_OV"; fi
        case "$(cat "$f")" in
            force_virtual) printf force_hardware > "$f" ;;
            *) printf force_virtual > "$f" ;;
        esac
        echo 'Status: ok'
        ;;
esac
""",
    )
    command(
        "cmd",
        """
if [ "$2" = list ] && [ ! -f "$STOP_SEEN" ]; then
    touch "$STOP_SEEN"
    echo '0|com.android.shell|1|handqa-stop|2000'
fi
""",
    )
    for name in ("settings", "sleep", "svc", "ime"):
        command(name, "exit 0\n")

    env = dict(
        os.environ,
        PATH=f"{commands}:{os.environ['PATH']}",
        DJB_OV=str(djb_ov),
        QA_OV=str(qa_ov),
        STOP_SEEN=str(tmp_path / "seen"),
    )

    def run_sh(script: str) -> None:
        subprocess.run(["sh", "-c", script], env=env, check=True, capture_output=True, text=True, timeout=10)

    gate = ScreenGate("SERIAL", shell=lambda _args: "", sleep=lambda _s: None)
    gate._saved_heads = "1"
    gate._saved_timeout = "120000"
    gate._saved_stay = "0"
    gate._saved_ime = "rocks.pkb.plektra.djb/.Plektra"
    # Render the phone-side stop watcher BEFORE any alternate-package keyboard toggle happens (like __enter__).
    watcher = gate._watcher_text()

    run_sh(gate._keyboard_script("change_qa_keyboard", package="rocks.pkb.plektra.djb"))
    run_sh(gate._keyboard_script("change_qa_keyboard", package="rocks.pkb.plektra.qa"))
    assert djb_ov.read_text() == "force_virtual"
    assert qa_ov.read_text() == "force_virtual"
    assert Path(screen_gate.KEYBOARD_JOURNAL).is_file()
    assert Path(f"{screen_gate.KEYBOARD_JOURNAL}.rocks.pkb.plektra.qa").is_file()

    # Now stop-card vanishes: the upfront watcher must restore BOTH packages and delete both journals.
    run_sh(watcher)
    assert djb_ov.read_text() == "force_hardware"
    assert qa_ov.read_text() == "absent"
    assert not Path(screen_gate.KEYBOARD_JOURNAL).exists()
    assert not Path(f"{screen_gate.KEYBOARD_JOURNAL}.rocks.pkb.plektra.qa").exists()
    assert Path(screen_gate.AWAKE_STOPPED).is_file()


def test_run_chord_batch_legacy_and_modern_gate_and_ime_restore() -> None:
    calls: list[str] = []

    class _Overlay:
        def __init__(self, n_trials: int) -> None:
            self.presses = ["done"] * n_trials + ["done"]

        def show(self, *_args) -> None:
            pass

        def pressed(self) -> str | None:
            return self.presses.pop(0) if self.presses else None

        def show_wait(self, *_args, **_kwargs) -> None:
            pass

    class _LegacyGate:
        def hold(self, _reason: str) -> None:
            calls.append("hold")

        def yield_to_human(self, _action: str, **_kwargs) -> None:
            calls.append("yield")

        def user_stopped(self) -> bool:
            return False

        def set_ime(self, ime_id: str) -> None:
            calls.append(f"ime:{ime_id}")

        def keyboard_state(self) -> KeyboardState:
            return KeyboardState(None, "external", False)

        def restore_keyboard(self, _wanted: str, state: KeyboardState) -> KeyboardState:
            return state

    class _Controller:
        device = object()

        def teleport_to_activity(self, *_args, **_kwargs) -> None:
            calls.append("teleport")

    results = run_chord_batch(
        _Controller(),  # type: ignore[arg-type]
        [ChordTrial(prompt="Test", verify_mode="confirm", ime="com.google/.LatinIME")],
        Console(file=io.StringIO()),
        _LegacyGate(),
        overlay=_Overlay(1),
        gate_entered=True,
    )
    assert len(results) == 1 and results[0].passed is True
    assert calls[0:2] == ["hold", "ime:com.google/.LatinIME"]

    # Modern gate with require_shown kwarg + restore_default_ime when next trial omits ime, without retrying internal TypeError.
    modern_calls: list[str] = []

    class _ModernGate:
        def hold(self, _reason: str) -> None:
            modern_calls.append("hold")

        def yield_to_human(self, _action: str, **_kwargs) -> None:
            modern_calls.append("yield")

        def user_stopped(self) -> bool:
            return False

        def set_ime(self, ime_id: str) -> None:
            modern_calls.append(f"set_ime:{ime_id}")

        def restore_default_ime(self) -> None:
            modern_calls.append("restore_default_ime")

        def keyboard_state(self) -> KeyboardState:
            return KeyboardState(None, "auto", False)

        def restore_keyboard(self, _wanted: str, state: KeyboardState, *, require_shown: bool = True) -> KeyboardState:
            modern_calls.append(f"restore_keyboard:require_shown={require_shown}")
            return state

    results2 = run_chord_batch(
        _Controller(),  # type: ignore[arg-type]
        [
            ChordTrial(prompt="Bisect step", verify_mode="confirm", ime="com.google/.LatinIME"),
            ChordTrial(prompt="Back to default", verify_mode="confirm", ime=None),
        ],
        Console(file=io.StringIO()),
        _ModernGate(),
        overlay=_Overlay(2),
        gate_entered=True,
    )
    assert [r.passed for r in results2] == [True, True]
    assert "set_ime:com.google/.LatinIME" in modern_calls
    idx_set = modern_calls.index("set_ime:com.google/.LatinIME")
    idx_res = modern_calls.index("restore_default_ime")
    assert idx_res > idx_set
    assert modern_calls.count("restore_keyboard:require_shown=False") == 2

    # A TypeError raised inside restore_keyboard must NOT retry a second toggle (caught once before loop by signature).
    toggle_calls = [0]

    class _CrashingRestoreGate(_ModernGate):
        def restore_keyboard(self, _wanted: str, _state: KeyboardState, *, require_shown: bool = True) -> KeyboardState:
            toggle_calls[0] += 1
            raise TypeError("internal type bug")

    res_err = run_chord_batch(
        _Controller(),  # type: ignore[arg-type]
        [ChordTrial(prompt="Fail once", verify_mode="confirm")],
        Console(file=io.StringIO()),
        _CrashingRestoreGate(),
        overlay=_Overlay(1),
        gate_entered=True,
    )
    assert toggle_calls[0] == 1
    assert res_err[0].passed is False
    assert "internal type bug" in res_err[0].error


def test_trial_key_distinguishes_ime_without_breaking_golden_default_hash() -> None:
    expected_legacy = hashlib.sha1("\x1f".join(["", "Step one", "", "confirm", "\n"]).encode()).hexdigest()[:12]
    base = ChordTrial(prompt="Step one", verify_mode="confirm")
    explicit_none = ChordTrial(prompt="Step one", verify_mode="confirm", ime=None)
    with_plektra = ChordTrial(prompt="Step one", verify_mode="confirm", ime="rocks.pkb.plektra.djb/.Plektra")
    with_spaces = ChordTrial(prompt="Step one", verify_mode="confirm", ime=" rocks.pkb.plektra.djb/.Plektra ")
    with_gboard = ChordTrial(
        prompt="Step one", verify_mode="confirm", ime="com.google.android.inputmethod.latin/.LatinIME"
    )

    assert trial_key(base) == expected_legacy
    assert trial_key(explicit_none) == expected_legacy
    assert trial_key(with_spaces) == trial_key(with_plektra)
    assert len({trial_key(base), trial_key(with_plektra), trial_key(with_gboard)}) == 3
