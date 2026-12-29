"""Hands-off signal for the time this harness drives the phone.

The on-device signals match stayturgid screen control, and they use adb only.
Nothing from an ops repo is installed on the phone or imported here.

Inverted colors mean the harness has the screen. Ordinary colors mean the
person should type. The notification shade carries only that action. Heads-up
banners stay off for the session so a popup cannot cover the field, and the
previous value is put back on the way out.

The harness also keeps the screen on for the pass. It does not assume Wakey or
any other stay-awake app. A shade card, "Swipe away to stop testing", clears
inversion and that wake lock on the phone even when the computer run is gone.
"""

from __future__ import annotations

import base64
import math
import os
import re
import secrets
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from xml.etree import ElementTree
from collections.abc import Callable, Sequence

from handqa.config import is_plektra_package, keyboard_package
from handqa.profiles import plektra as plektra_profile

DEFAULT_PACKAGE = plektra_profile.DEFAULT_PACKAGE
PREFS_PATH = plektra_profile.PREFS_PATH

IME_ID = re.compile(r"(?m)^\s*mCur(?:Ime)?Id=([^/\s]+)/")
IME_SHOWN = re.compile(r"\bmInputShown=(true|false)\b")
IME_COMPONENT_RE = re.compile(r"^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+/[A-Za-z0-9_.$]+\Z")
_IME_COMPONENT_RE = IME_COMPONENT_RE
MODE_OVERRIDE = plektra_profile.MODE_OVERRIDE
TOGGLE_ACTION = plektra_profile.TOGGLE_ACTION


@dataclass(frozen=True)
class KeyboardState:
    override: str | None
    mode: str
    view_shown: bool

    def __str__(self) -> str:
        return f"{self.mode} (override={self.override or 'none'}, IME window={'shown' if self.view_shown else 'hidden'})"


INVERSION_KEY = "accessibility_display_inversion_enabled"
HEADS_UP_KEY = "heads_up_notifications_enabled"
TIMEOUT_KEY = "screen_off_timeout"
STAY_KEY = "stay_on_while_plugged_in"
NOTIFY_TAG = "handqa-presence"
STOP_TAG = "handqa-stop"
START_TAG = "handqa-start"
UNLOCK_TAG = "handqa-unlock"
UNLOCK_POLL_S = 2.0
UNLOCK_TITLE = "Unlock phone to start QA"
UNLOCK_BODY = "Unlock the phone; then press Start when asked."
# The end-of-batch card (end_state.py). It must outlive the run: never add it to anything that snoozes.
STATE_TAG = "handqa-state"
RETIRE_WAIT_S = 10.0  # how long an earlier run's phone watcher may take to restore the settings
STOP_TEXT = "Swipe away to stop testing"
SNOOZE_MS = "2147483647"
AWAKE_MS = "86400000"
AWAKE_SCRIPT = "/data/local/tmp/handqa-awake.sh"
AWAKE_PID = "/data/local/tmp/handqa-awake.pid"
AWAKE_LOG = "/data/local/tmp/handqa-awake.log"
AWAKE_RELEASE = "/data/local/tmp/handqa-release"
AWAKE_STOPPED = "/data/local/tmp/handqa-stopped"
AWAKE_NOTES = "/data/local/tmp/handqa-notes.txt"
KEYBOARD_JOURNAL = "/data/local/tmp/handqa-keyboard-mode"
KEYBOARD_LOCK = "/data/local/tmp/handqa-keyboard-lock"
_FOREGROUND_RE = re.compile(r"\bu\d+\s+([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)/")
_LOCK_MARKERS = (
    "mDreamingLockscreen=true",
    "isKeyguardShowing=true",
    "mShowingLockscreen=true",
)
IDLE_PACKAGES = frozenset(
    {
        "",
        "bitpit.launcher",
        "com.android.launcher3",
        "com.android.systemui",
        "com.google.android.apps.nexuslauncher",
        "com.sec.android.app.launcher",
    }
)

Shell = Callable[[Sequence[str]], str]


def shell_line(args: Sequence[str]) -> str:
    """One device-shell command. adb joins argv on spaces and the phone splits again."""
    return " ".join(shlex.quote(part) for part in args)


def adb_shell(serial: str, args: Sequence[str]) -> str:
    try:
        proc = subprocess.run(
            ["adb", "-s", serial, "shell", shell_line(args)],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"adb shell timed out: {shell_line(args)}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(detail or f"adb shell failed: {' '.join(args)}")
    return proc.stdout.replace("\r", "")


def unsnooze(shell: Shell, wanted: Callable[[str], bool]) -> None:
    """Unsnooze every notification whose tag `wanted` accepts. A later post of a snoozed tag stays hidden."""
    try:
        listing = shell(["cmd", "notification", "snoozed"])
    except Exception:
        return
    for line in listing.splitlines():
        key = line.split(" snoozed", 1)[0].strip()
        parts = [part.strip() for part in key.split("|")]
        if len(parts) < 4 or not wanted(parts[3]):
            continue
        try:
            shell(["cmd", "notification", "unsnooze", key])
        except Exception:
            continue


def _snooze_tags(shell: Shell, tags: set[str]) -> None:
    try:
        listing = shell(["cmd", "notification", "list"])
    except Exception:
        return
    for line in listing.splitlines():
        parts = [part.strip() for part in line.split("|")]
        if len(parts) >= 4 and parts[3] in tags:
            try:
                shell(["cmd", "notification", "snooze", "--for", SNOOZE_MS, line.strip()])
            except Exception:
                continue


def is_locked_window_dump(text: str) -> bool:
    """True when `dumpsys window` reports a locked or dreaming keyguard."""
    return any(marker in text for marker in _LOCK_MARKERS)


def wait_for_unlock(
    serial: str,
    *,
    timeout_s: float | None = 900.0,
    poll_s: float = UNLOCK_POLL_S,
    shell: Shell | None = None,
    sleep: Callable[[float], None] = time.sleep,
    on_locked: Callable[[], None] | None = None,
) -> bool:
    """Wake the screen and poll ADB with zero model tokens until unlocked.

    Returns True if the phone started locked and waited to unlock, False if already unlocked.
    """
    run_shell = shell or (lambda args: adb_shell(serial, args))
    if not math.isfinite(poll_s) or poll_s <= 0:
        raise ValueError("poll_s must be finite and positive")
    if timeout_s is not None and not math.isfinite(timeout_s):
        raise ValueError("timeout_s must be finite or None")
    run_shell(["input", "keyevent", "KEYCODE_WAKEUP"])
    run_shell(["wm", "dismiss-keyguard"])
    if not is_locked_window_dump(run_shell(["dumpsys", "window"])):
        return False
    if timeout_s is not None and timeout_s <= 0:
        raise RuntimeError("Unlock the phone once. The harness will not enter a PIN.")

    unsnooze(run_shell, lambda tag: tag == UNLOCK_TAG)
    run_shell(["cmd", "notification", "post", "-t", UNLOCK_TITLE, UNLOCK_TAG, UNLOCK_BODY])
    if on_locked is not None:
        on_locked()

    elapsed = 0.0
    try:
        while True:
            if timeout_s is not None and elapsed >= timeout_s:
                raise RuntimeError("Unlock the phone once. The harness will not enter a PIN.")
            step_s = poll_s if timeout_s is None else min(poll_s, timeout_s - elapsed)
            iter_started = time.monotonic()
            sleep(step_s)
            run_shell(["wm", "dismiss-keyguard"])
            unlocked = not is_locked_window_dump(run_shell(["dumpsys", "window"]))
            elapsed += max(step_s, time.monotonic() - iter_started)
            if unlocked:
                return True
    finally:
        _snooze_tags(run_shell, {UNLOCK_TAG})


def _heads_restore_line(saved: str) -> str:
    if saved in {"0", "1"}:
        return f"settings put global {HEADS_UP_KEY} {saved}"
    if saved in {"", "null"}:
        return f"settings delete global {HEADS_UP_KEY}"
    return ""


# The handset lock serializes mode changes with rollback when a swipe lands mid-toggle.
_KEYBOARD_COMMANDS = r"""
lock_qa_keyboard() {
    attempts=0
    until mkdir "$keyboard_lock" 2>/dev/null; do
        attempts=$((attempts + 1))
        [ "$attempts" -lt 100 ] || return 1
        sleep 0.1
    done
    trap 'rmdir "$keyboard_lock"' EXIT
    trap 'exit 1' HUP INT TERM
}

qa_keyboard_override() {
    prefs=$(run-as "$keyboard_package" cat "$keyboard_prefs") || return 1
    override=$(printf '%s\n' "$prefs" | grep -F "$keyboard_key")
    case "$override" in
        '') echo absent ;;
        *'>force_hardware</string>'*) echo force_hardware ;;
        *'>force_virtual</string>'*) echo force_virtual ;;
        *) return 1 ;;
    esac
}

toggle_qa_keyboard() {
    # NEW_TASK | MULTIPLE_TASK | EXCLUDE_FROM_RECENTS: keep the finishing
    # toggle activity out of the IME's settings task and out of Recents.
    output=$(am start -W -f 0x18800000 -a "$keyboard_action" -n "$keyboard_activity") || return 1
    printf '%s\n' "$output" | grep -qF 'Status: ok'
}

clear_qa_keyboard() {
    output=$(am broadcast -n "$keyboard_receiver" --ez clearSoftwareOverride true) || return 1
    printf '%s\n' "$output" | grep -qF 'result=0, data="Temporary software-keyboard mode cleared"'
}

wait_qa_keyboard_change() {
    attempts=0
    while [ "$attempts" -lt 20 ]; do
        current=$(qa_keyboard_override) || return 1
        [ "$current" = "$1" ] || return 0
        attempts=$((attempts + 1))
        sleep 0.1
    done
    return 1
}

change_qa_keyboard() (
    lock_qa_keyboard || exit 1
    [ ! -f "$keyboard_stop" ] && [ ! -f "$keyboard_release" ] && [ -f "$keyboard_watcher" ] || exit 1
    before=$(qa_keyboard_override) || exit 1
    if [ ! -f "$keyboard_journal" ]; then
        original=$before
        # Confirm this build supports clearing an absent override before changing it.
        if [ "$original" = absent ]; then
            clear_qa_keyboard || exit 1
        fi
        printf '%s %s %s\n' "$keyboard_batch" "$keyboard_package" "$original" > "$keyboard_journal" || exit 1
    else
        read -r saved_batch saved_package original < "$keyboard_journal" || exit 1
        [ "$saved_batch" = "$keyboard_batch" ] && [ "$saved_package" = "$keyboard_package" ] || exit 1
    fi
    toggle_qa_keyboard && wait_qa_keyboard_change "$before"
)

restore_qa_keyboard() (
    lock_qa_keyboard || exit 75
    [ -f "$keyboard_journal" ] || exit 0
    read -r saved_batch saved_package original < "$keyboard_journal" || exit 1
    [ "$saved_batch" = "$keyboard_batch" ] && [ "$saved_package" = "$keyboard_package" ] || exit 1
    case "$original" in
        absent|force_hardware|force_virtual) ;;
        *) exit 1 ;;
    esac
    current=$(qa_keyboard_override) || exit 1
    if [ "$current" != "$original" ]; then
        if [ "$original" = absent ]; then
            clear_qa_keyboard && wait_qa_keyboard_change "$current" || exit 1
        else
            # An absent override may take two toggles to get back to forced hardware.
            for attempt in 1 2; do
                toggle_qa_keyboard && wait_qa_keyboard_change "$current" || exit 1
                current=$(qa_keyboard_override) || exit 1
                [ "$current" != "$original" ] || break
            done
        fi
    fi
    [ "$(qa_keyboard_override)" = "$original" ] || exit 1
    rm -f "$keyboard_journal"
)

restore_qa_keyboard_after_stop() {
    # An in-flight Android activity can outlast one lock wait. Keep the
    # watcher and journal alive until that command has released the lock.
    until restore_qa_keyboard; do
        [ "$?" -eq 75 ] || return 1
    done
}

restore_extra_qa_keyboards_after_stop() {
    for extra_journal in "$keyboard_journal".*; do
        [ -f "$extra_journal" ] || continue
        read -r saved_batch saved_package _ < "$extra_journal" || return 1
        [ "$saved_batch" = "$keyboard_batch" ] || continue
        case "$saved_package" in
            rocks.pkb.plektra*) ;;
            *) continue ;;
        esac
        (
            keyboard_package="$saved_package"
            keyboard_journal="$extra_journal"
            keyboard_activity="$saved_package/$keyboard_toggle_class"
            keyboard_receiver="$saved_package/$keyboard_receiver_class"
            restore_qa_keyboard_after_stop
        ) || return 1
    done
}
"""


class ScreenGate:
    """Context manager. Enter keeps the screen on and suppresses heads-up popups.

    Exit releases that wake lock and restores the saved settings. Swiping the
    stop card does the same from the phone.
    """

    def __init__(
        self,
        serial: str,
        *,
        shell: Shell | None = None,
        sleep: Callable[[float], None] | None = None,
        allowed_packages: set[str] | None = None,
        countdown_s: float = 10,
        read_s: float = 4,
        overlay_package: str | None = None,
        wait_unlock_s: float | None = 0.0,
        unlock_poll_s: float = UNLOCK_POLL_S,
        on_locked: Callable[[], None] | None = None,
    ) -> None:
        self.overlay_package = overlay_package  # the button-bar app; the phone watcher hides its bar on exit
        if not serial.strip():
            raise RuntimeError("ADB_TARGET is required while the harness drives the screen")
        self.serial = serial.strip()
        self._shell = shell or (lambda args: adb_shell(self.serial, args))
        self._sleep = sleep or time.sleep
        self.allowed = set(IDLE_PACKAGES)
        if allowed_packages:
            self.allowed.update(allowed_packages)
        self.countdown_s = countdown_s
        self.read_s = read_s
        self.wait_unlock_s = wait_unlock_s
        self.unlock_poll_s = unlock_poll_s
        self.on_locked = on_locked
        self._saved_heads: str | None = None
        self._saved_timeout: str | None = None
        self._saved_stay: str | None = None
        self.took_screen = False  # True once an earlier run's stop mark is gone, so user_stopped() is this run's
        self._restored = False
        self._keyboard_package = keyboard_package()
        self._active_keyboard_package: str | None = None
        self._keyboard_changed = False
        self._keyboard_changed_packages: set[str] = set()
        self._keyboard_batch = secrets.token_hex(8)
        self._saved_ime: str | None = None
        self._expected_ime: str | None = None
        self._ime_changed = False

    def __enter__(self) -> ScreenGate:
        self._restored = False
        self._active_keyboard_package = None
        self._keyboard_changed = False
        self._keyboard_changed_packages = set()
        self._keyboard_batch = secrets.token_hex(8)
        self._expected_ime = None
        self._ime_changed = False
        self._retire_previous_watcher()
        self._saved_heads = None
        self._saved_timeout = None
        self._saved_stay = None
        heads = self._get("global", HEADS_UP_KEY).strip()
        try:
            self._saved_ime = self._get("secure", "default_input_method").strip()
        except Exception:
            self._saved_ime = None
        timeout = self._digits("system", TIMEOUT_KEY)
        if timeout == AWAKE_MS:
            self._saved_heads = heads
            self._saved_timeout = timeout
            self._saved_stay = self._digits("global", STAY_KEY)
            self._restore()
            raise RuntimeError(
                f"{TIMEOUT_KEY} is {AWAKE_MS} (this harness's own stay-awake value, left by a run that did not "
                "restore it); set the real screen timeout first, e.g. settings put system screen_off_timeout 60000"
            )
        stay = self._digits("global", STAY_KEY)
        try:
            self._wake_and_unlock()
            self._saved_heads = heads
            self._put("global", HEADS_UP_KEY, "0")
            if self._get("global", HEADS_UP_KEY).strip() != "0":
                raise RuntimeError(
                    "heads-up notifications stayed on; refusing to control the screen"
                )
            self._saved_timeout = timeout
            self._saved_stay = stay
            self._hold_awake()
            self._shell(["sh", "-c", f"rm -f {AWAKE_STOPPED}"])
            self.took_screen = True
            self._unsnooze_ours()
            self._notify(STOP_TEXT, STOP_TEXT, STOP_TAG)
            self._start_watcher()
            self._wait_for_stop_card()
            self._collapse()
            self._gate()
        except BaseException:
            self._restore()
            raise
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if not self._restored:  # a recorded run restores the phone early, before the video is written
            self._restore()
            self._restored = True
        return False

    def hold(self, reason: str) -> None:
        """Inverted screen. The person leaves the phone alone."""
        # One adb call (it runs between trials, while the person waits): invert, read back, close the
        # shade, post the card.
        card = shell_line(["cmd", "notification", "post", "-t", "Hands off", NOTIFY_TAG, "Hands off"])
        if not self._set_inversion(True, f"cmd statusbar collapse >/dev/null 2>&1; {card} >/dev/null"):
            raise RuntimeError(
                "display inversion did not turn on (or the card was not posted); refusing to control the screen"
            )

    def _switch_ime_and_verify(self, wanted: str) -> None:
        if self._get("secure", "default_input_method").strip() == wanted:
            return
        self._shell(["ime", "set", wanted])
        for _ in range(10):
            if self._get("secure", "default_input_method").strip() == wanted:
                return
            self._sleep(0.1)
        raise RuntimeError(f"active IME did not become {wanted}")

    def set_ime(self, ime_id: str) -> None:
        """Switch Android's active input method and track it for exit/stop-card restoration."""
        wanted = ime_id.strip()
        if not wanted:
            return
        if not IME_COMPONENT_RE.fullmatch(wanted):
            raise ValueError(f"invalid IME component id: {wanted!r}")
        if self.took_screen and (
            not self._saved_ime or self._saved_ime == "null" or not IME_COMPONENT_RE.fullmatch(self._saved_ime)
        ):
            raise RuntimeError("cannot switch IME without saved initial IME on phone watcher")
        current = self._get("secure", "default_input_method").strip()
        if (
            not self.took_screen
            and self._saved_ime is None
            and current
            and current != "null"
            and IME_COMPONENT_RE.fullmatch(current)
        ):
            self._saved_ime = current
        self._expected_ime = wanted
        if current == wanted:
            return
        self._ime_changed = True
        self._switch_ime_and_verify(wanted)

    def restore_default_ime(self) -> None:
        """Switch back to the initial IME before a trial with no explicit `ime:` setting."""
        self._expected_ime = None
        if (
            self._ime_changed
            and self._saved_ime
            and self._saved_ime != "null"
            and IME_COMPONENT_RE.fullmatch(self._saved_ime)
        ):
            self._switch_ime_and_verify(self._saved_ime)

    def keyboard_state(self, *, allow_external: bool = False) -> KeyboardState:
        package = self._keyboard_package
        if not package or not is_plektra_package(package):
            raise RuntimeError(
                "software_keyboard mode toggling requires a supported IME profile "
                "(currently Plektra: set HANDQA_PROFILE=plektra and HANDQA_PACKAGE)"
            )
        # Read active IME and Plektra preferences in one shell call so switched Plektra
        # packages and external IMEs both work without breaking single-call callers.
        pattern = shell_line(['name="software_keyboard_mode(_runtime_override)?"'])
        prefs_path = shell_line([PREFS_PATH])
        script = (
            'im=$(dumpsys input_method | grep -E "mCurId=|mCurImeId=|mInputShown=") || true; '
            'cur=$(printf "%s\\n" "$im" | sed -n -e "s/^[[:space:]]*mCurId=\\([^/]*\\)\\/.*/\\1/p" -e "s/^[[:space:]]*mCurImeId=\\([^/]*\\)\\/.*/\\1/p" | head -n 1); '
            'case "$cur" in rocks.pkb.plektra*|' + shlex.quote(package) + ') '
            f'prefs=$(run-as "$cur" cat {prefs_path}) || exit 1; '
            f'printf "%s\\n" "$prefs" | grep -E {pattern} ;; '
            'esac; '
            'printf "%s\\n" "$im"'
        )
        data = self._shell(["sh", "-c", script])
        ime = IME_ID.search(data)
        shown = IME_SHOWN.search(data)
        if ime is None or shown is None:
            raise RuntimeError(f"could not read the active IME window for {package}")
        cur_pkg = ime[1]
        if not cur_pkg.startswith("rocks.pkb.plektra") and cur_pkg != package:
            if allow_external or (
                self._expected_ime is not None and cur_pkg == self._expected_ime.partition("/")[0]
            ):
                self._active_keyboard_package = None
                return KeyboardState(None, "external", shown[1] == "true")
            raise RuntimeError(f"active IME is {cur_pkg}, expected {package}")
        self._active_keyboard_package = cur_pkg
        values = {}
        for line in data.splitlines():
            if line.lstrip().startswith("<string "):
                item = ElementTree.fromstring(line.strip())
                values[item.attrib["name"]] = item.text
        override = values.get(MODE_OVERRIDE)
        mode = override or values.get("software_keyboard_mode") or "auto"
        # Auto with a connected physical keyboard uses the hardware surface. Android can report
        # its compact control bar as an input window, so mInputShown alone cannot distinguish it.
        return KeyboardState(override, mode, shown[1] == "true")

    def restore_keyboard(
        self,
        wanted: str,
        state: KeyboardState,
        *,
        require_shown: bool = True,
        allow_external: bool = False,
    ) -> KeyboardState:
        if state.mode == "external":
            if not allow_external and (
                self._expected_ime is None or self._expected_ime.startswith("rocks.pkb.plektra")
            ):
                raise RuntimeError("external IME is only allowed on trials with ime set")
            if wanted == "shown":
                raise RuntimeError("software_keyboard: shown requires a Plektra IME, not an external IME")
            return state
        showing = wanted == "shown" and require_shown
        mode = "force_virtual" if wanted == "shown" else "force_hardware"
        if (state.mode == mode and (not showing or state.view_shown)) or (wanted != "shown" and state.mode == "auto"):
            return state

        target_pkg = self._active_keyboard_package or self._keyboard_package
        if state.mode != mode:
            self._keyboard_changed = True
            if target_pkg:
                self._keyboard_changed_packages.add(target_pkg)
            try:
                self._shell(["sh", "-c", self._keyboard_script("change_qa_keyboard", package=target_pkg)])
            except RuntimeError as exc:
                raise RuntimeError("could not change the software keyboard with phone-side rollback") from exc
        for _ in range(4):
            restored = self.keyboard_state()
            if restored.mode == mode and (not showing or restored.view_shown):
                return restored
            self._sleep(0.12)
        raise RuntimeError(f"software keyboard did not become {wanted}: {restored}")

    def yield_to_human(self, action: str, *, shade: bool = True) -> None:
        """Ordinary colors. The shade shows the action, then closes before typing.

        With the on-screen bar, post the action without opening the shade.
        """
        text = action.strip()
        card = shell_line(["cmd", "notification", "post", "-t", text, NOTIFY_TAG, text]) if text and not shade else ""
        if not self._set_inversion(False, f"{card} >/dev/null" if card else ""):
            raise RuntimeError("display inversion did not turn off")
        if not shade:
            return
        self._notify(text, text)
        self._expand()
        self._sleep(self.read_s)
        self._collapse()

    def user_stopped(self) -> bool:
        text = self._shell(["sh", "-c", f"test -f {AWAKE_STOPPED} && echo yes || true"])
        return text.strip() == "yes"

    def settle_watcher(self) -> None:
        """After exit or a swipe: wait, bounded, until the phone watcher is gone. Its last steps put the
        settings back and hide the button bar, so a card shown before that would vanish."""
        waited = 0.0
        while waited < RETIRE_WAIT_S and self._watcher_alive():
            self._sleep(0.5)
            waited += 0.5

    def foreground_package(self) -> str:
        text = self._shell(["dumpsys", "activity", "activities"])
        for line in text.splitlines():
            if "topResumedActivity" not in line and "mResumedActivity" not in line:
                continue
            match = _FOREGROUND_RE.search(line)
            if match:
                return match.group(1)
        return ""

    def _gate(self) -> None:
        package = self.foreground_package()
        if package in self.allowed:
            return
        self.hold(
            f"{package} is in front. Taking the screen in {self.countdown_s:g} seconds. "
            "Ctrl-C on the computer refuses."
        )
        self._sleep(self.countdown_s)

    def _restore(self) -> None:
        # Write the release file before snoozing. A missing stop card is a
        # swipe only when this file is absent, so exit is not an abort.
        self._release_awake()
        self._expected_ime = None
        if (
            self._ime_changed
            and self._saved_ime
            and self._saved_ime != "null"
            and IME_COMPONENT_RE.fullmatch(self._saved_ime)
        ):
            try:
                self._switch_ime_and_verify(self._saved_ime)
            except Exception as exc:
                print(f"QA could not verify that the original IME was restored: {exc}", file=sys.stderr)
            self._ime_changed = False
        if self._keyboard_changed:
            restore_pkgs = sorted(self._keyboard_changed_packages) or ([self._keyboard_package] if self._keyboard_package else [])
            for pkg in restore_pkgs:
                try:
                    self._shell(["sh", "-c", self._keyboard_script("restore_qa_keyboard", package=pkg)])
                except RuntimeError:
                    print("QA could not verify that the original keyboard mode was restored.", file=sys.stderr)
            self._keyboard_changed = False
            self._keyboard_changed_packages.clear()
        self._set_inversion(False)
        self._snooze_ours()
        saved = self._saved_heads
        self._saved_heads = None
        if saved is None:
            return
        if saved == "null" or saved == "":
            try:
                self._shell(["settings", "delete", "global", HEADS_UP_KEY])
            except Exception:
                return
            return
        try:
            self._put("global", HEADS_UP_KEY, saved)
        except Exception:
            return

    def _release_awake(self) -> None:
        try:
            self._shell(["sh", "-c", f"touch {AWAKE_RELEASE}"])
        except Exception:
            pass
        timeout = self._saved_timeout
        stay = self._saved_stay
        self._saved_timeout = None
        self._saved_stay = None
        if timeout is None and stay is None:
            return
        try:
            if timeout is not None:
                self._put("system", TIMEOUT_KEY, timeout)
            if stay is not None:
                self._put("global", STAY_KEY, stay)
                if stay == "0":
                    self._shell(["svc", "power", "stayon", "false"])
        except Exception:
            return

    def _hold_awake(self) -> None:
        self._put("system", TIMEOUT_KEY, AWAKE_MS)
        if self._get("system", TIMEOUT_KEY).strip() != AWAKE_MS:
            raise RuntimeError("screen timeout did not stick; refusing to control the screen")
        self._shell(["svc", "power", "stayon", "true"])
        stay = self._get("global", STAY_KEY).strip()
        # Android 16 writes 15 (AC, USB, wireless, and dock). Older builds write 7.
        if not stay.isdigit() or int(stay) == 0:
            raise RuntimeError("stay-awake did not stick; refusing to control the screen")

    def _wake_and_unlock(self) -> None:
        wait_for_unlock(
            self.serial,
            timeout_s=self.wait_unlock_s,
            poll_s=self.unlock_poll_s,
            shell=self._shell,
            sleep=self._sleep,
            on_locked=self.on_locked,
        )

    def _retire_previous_watcher(self) -> None:
        if self._watcher_alive():
            try:
                self._shell(["sh", "-c", f"touch {AWAKE_RELEASE}"])
            except Exception:
                return
            waited = 0.0
            while waited < RETIRE_WAIT_S and self._watcher_alive():
                self._sleep(0.5)
                waited += 0.5
            if self._watcher_alive():
                raise RuntimeError("an earlier run's phone watcher did not finish restoring the phone; try again")
            self._sleep(0.5)  # its last lines (snooze, rm) finish just after the pid file goes
        try:
            self._shell(["sh", "-c", f"rm -f {AWAKE_RELEASE} {AWAKE_STOPPED}"])
        except Exception:
            return

    def _watcher_alive(self) -> bool:
        try:
            text = self._shell(["sh", "-c", f"cat {AWAKE_PID} 2>/dev/null || true"])
        except Exception:
            return False
        pid = text.strip()
        if not pid.isdigit():
            return False
        try:
            alive = self._shell(
                ["sh", "-c", f"kill -0 {pid} >/dev/null 2>&1 && echo yes || true"]
            )
        except Exception:
            return False
        return alive.strip() == "yes"

    def _start_watcher(self) -> None:
        payload = base64.b64encode(self._watcher_text().encode()).decode()
        write = f"printf %s {payload} | base64 -d > {AWAKE_SCRIPT}"
        self._shell(["sh", "-c", write])
        start = (
            f"/system/bin/setsid sh {AWAKE_SCRIPT} </dev/null >{AWAKE_LOG} 2>&1 & echo started"
        )
        self._shell(["sh", "-c", start])

    def _keyboard_script(self, action: str, package: str | None = None) -> str:
        package = package or self._keyboard_package
        if not package or not is_plektra_package(package):
            raise RuntimeError(
                "software_keyboard mode toggling requires a supported IME profile "
                "(currently Plektra: set HANDQA_PROFILE=plektra and HANDQA_PACKAGE)"
            )
        journal = KEYBOARD_JOURNAL if package == self._keyboard_package else f"{KEYBOARD_JOURNAL}.{package}"
        values = {
            "package": package,
            "batch": self._keyboard_batch,
            "prefs": PREFS_PATH,
            "key": f'name="{MODE_OVERRIDE}"',
            "action": TOGGLE_ACTION,
            "activity": f"{package}/{plektra_profile.TOGGLE_ACTIVITY_CLASS}",
            "receiver": f"{package}/{plektra_profile.TEST_RECEIVER_CLASS}",
            "toggle_class": plektra_profile.TOGGLE_ACTIVITY_CLASS,
            "receiver_class": plektra_profile.TEST_RECEIVER_CLASS,
            "journal": journal,
            "lock": KEYBOARD_LOCK,
            "stop": AWAKE_STOPPED,
            "release": AWAKE_RELEASE,
            "watcher": AWAKE_PID,
        }
        config = "\n".join(f"keyboard_{key}={shlex.quote(value)}" for key, value in values.items())
        return f"{config}\n{_KEYBOARD_COMMANDS}\n{action}"

    def _watcher_text(self) -> str:
        timeout = self._saved_timeout
        stay = self._saved_stay
        lines = [
            "#!/system/bin/sh",
            f"tag={STOP_TAG}",
            f"release={AWAKE_RELEASE}",
            f"stopped={AWAKE_STOPPED}",
            f"notes={AWAKE_NOTES}",
            f"echo $$ > {AWAKE_PID}",
            "missing=0",
            "seen=0",
            "while true; do",
            '  if [ -f "$release" ]; then',
            "    echo release",
            "    break",
            "  fi",
            "  sleep 1",
            '  if [ -f "$release" ]; then',
            "    echo release",
            "    break",
            "  fi",
            '  cmd notification list > "$notes" || true',
            '  if grep -F "|$tag|" "$notes" >/dev/null; then',
            "    seen=1",
            "    missing=0",
            "    continue",
            "  fi",
            '  if [ "$seen" -eq 0 ]; then',
            "    continue",
            "  fi",
            '  if [ -f "$release" ]; then',
            "    echo release",
            "    break",
            "  fi",
            "  missing=$((missing + 1))",
            '  if [ "$missing" -ge 2 ]; then',
            '    echo stopped > "$stopped"',
            "    echo stopped",
            "    break",
            "  fi",
            "done",
            f"settings put secure {INVERSION_KEY} 0",
            f"settings put system {TIMEOUT_KEY} {timeout}",
            f"settings put global {STAY_KEY} {stay}",
        ]
        if stay == "0":
            lines.append("svc power stayon false")
        if self.overlay_package:
            pkg = shlex.quote(self.overlay_package)
            lines.append(f"am broadcast -f 0x20 -a {pkg}.HIDE -p {pkg} >/dev/null 2>&1 || true")
        heads = _heads_restore_line(self._saved_heads or "")
        if heads:
            lines.append(heads)
        lines.extend(
            [
                'cmd notification list > "$notes" || true',
                "while IFS= read -r row; do",
                '  case "$row" in',
                (
                    f'    *"|{STOP_TAG}|"*|*"|{NOTIFY_TAG}|"*|*"|{START_TAG}|"*|*"|{UNLOCK_TAG}|"*) '
                    f'cmd notification snooze --for {SNOOZE_MS} "$row" || true ;;'
                ),
                "  esac",
                'done < "$notes"',
            ]
        )
        if self._saved_ime and self._saved_ime != "null" and IME_COMPONENT_RE.fullmatch(self._saved_ime):
            lines.append(f"ime set {shlex.quote(self._saved_ime)} >/dev/null 2>&1 || true")
        if self._keyboard_package and is_plektra_package(self._keyboard_package):
            lines.append(
                self._keyboard_script(
                    'restore_qa_keyboard_after_stop || echo "keyboard mode restore failed"\n'
                    'restore_extra_qa_keyboards_after_stop || echo "keyboard mode restore failed"'
                )
            )
        lines.extend(
            [
                f'rm -f "$release" {AWAKE_PID} {AWAKE_SCRIPT} "$notes"',
                "echo done",
            ]
        )
        return "\n".join(lines) + "\n"

    def _set_inversion(self, enabled: bool, then: str = "") -> bool:
        """Set and read back in one adb call; `then` is more shell for the same call."""
        state = "1" if enabled else "0"
        script = f"settings put secure {INVERSION_KEY} {state}; settings get secure {INVERSION_KEY}"
        if then:
            script += f"; {then}"
        try:
            return self._shell(["sh", "-c", script]).strip() == state
        except Exception:
            return False

    def _notify(self, title: str, body: str, tag: str = NOTIFY_TAG) -> None:
        self._shell(["cmd", "notification", "post", "-t", title, tag, body])

    def _our_tag(self, tag: str) -> bool:
        return tag in {STOP_TAG, NOTIFY_TAG, START_TAG} or tag.startswith(f"{STOP_TAG}-") or tag.startswith(
            f"{NOTIFY_TAG}-"
        )

    def _unsnooze_ours(self) -> None:
        # Exit snoozes these tags because this Android build has no cancel.
        # A later post of a snoozed tag stays hidden, and a hidden stop card
        # must not look like the person swiped it.
        unsnooze(self._shell, self._our_tag)

    def _tag_listed(self, tag: str) -> bool:
        try:
            listing = self._shell(["cmd", "notification", "list"])
        except Exception:
            return False
        needle = f"|{tag}|"
        return any(needle in line for line in listing.splitlines())

    def _wait_for_stop_card(self) -> None:
        for attempt in range(6):
            if self._tag_listed(STOP_TAG):
                return
            self._unsnooze_ours()
            self._notify(STOP_TEXT, STOP_TEXT, STOP_TAG)
            self._sleep(0.4)
        raise RuntimeError("stop card did not appear; refusing to control the screen")

    def _snooze_ours(self) -> None:
        _snooze_tags(self._shell, {NOTIFY_TAG, STOP_TAG, START_TAG, UNLOCK_TAG})

    def _collapse(self) -> None:
        try:
            self._shell(["cmd", "statusbar", "collapse"])
        except Exception:
            return

    def _expand(self) -> None:
        try:
            self._shell(["cmd", "statusbar", "expand-notifications"])
        except Exception:
            return

    def _digits(self, namespace: str, key: str) -> str:
        raw = self._get(namespace, key).strip()
        if not raw.isdigit():
            raise RuntimeError(f"{key} is {raw!r}; refusing to change the screen timeout")
        return raw

    def _get(self, namespace: str, key: str) -> str:
        return self._shell(["settings", "get", namespace, key])

    def _put(self, namespace: str, key: str, value: str) -> None:
        self._shell(["settings", "put", namespace, key, value])


def require_serial() -> str:
    import os

    serial = os.environ.get("ADB_TARGET", "").strip()
    if not serial:
        raise SystemExit(
            "ERROR: ADB_TARGET is required while the harness drives the screen"
        )
    return serial
