"""Tests for direct deep-link navigation (action/data_uri/extras) and verify_mode='confirm'."""

from __future__ import annotations

from pathlib import Path

from handqa.hitl_runner import ChordTrial, read_suite, run_chord_batch


class _FakeOverlay:
    def __init__(self, presses: list[str | None]) -> None:
        self._presses = list(presses)
        self.shown: list[tuple[str, tuple[str, ...]]] = []

    def show(self, text: str, buttons: tuple[str, ...]) -> None:
        self.shown.append((text, buttons))

    def pressed(self) -> str | None:
        return self._presses.pop(0) if self._presses else None

    def show_wait(self, *_args: object, **_kwargs: object) -> None:
        pass


class _FakeController:
    def __init__(self) -> None:
        self.device = object()
        self.teleports: list[dict[str, object]] = []
        self.focused = 0

    def teleport_to_activity(
        self,
        package: str,
        activity: str,
        action: str | None = None,
        data_uri: str | None = None,
        extras: dict[str, object] | None = None,
    ) -> None:
        self.teleports.append(
            {
                "package": package,
                "activity": activity,
                "action": action,
                "data_uri": data_uri,
                "extras": extras,
            }
        )

    def focus_and_clear(self, **_kwargs: object) -> object:
        self.focused += 1
        raise AssertionError("confirm trial without a field must not call focus_and_clear")


def test_read_suite_propagates_deeplink_and_verify_mode(tmp_path: Path) -> None:
    suite_file = tmp_path / "deeplink.yaml"
    suite_file.write_text(
        """
name: deeplink_test
phases:
  - name: open_setting
    package: rocks.pkb.plektra.qa
    activity: rocks.pkb.plektra.SettingsActivity
    action: android.intent.action.VIEW
    data_uri: plektra://setting/hardware.multi_tap_timeout
    verify_mode: confirm
    trials:
      - prompt: Check the Multi-tap timeout slider and tap Done.
        expect: multi_tap_slider_ok
""",
        encoding="utf-8",
    )
    suite = read_suite(suite_file)
    assert len(suite.trials) == 1
    trial = suite.trials[0]
    assert trial.action == "android.intent.action.VIEW"
    assert trial.data_uri == "plektra://setting/hardware.multi_tap_timeout"
    assert trial.verify_mode == "confirm"
    assert trial.expect == "multi_tap_slider_ok"


def test_confirm_trial_opens_deeplink_and_passes_on_done() -> None:
    controller = _FakeController()
    # First press ends the trial with "done"; end card then receives "done" to finish.
    overlay = _FakeOverlay(["done", "done"])
    trial = ChordTrial(
        prompt="Toggle Email shortcuts OFF and tap Done.",
        expect="email_toggle_off",
        verify_mode="confirm",
        package="rocks.pkb.plektra.qa",
        activity="rocks.pkb.plektra.SettingsActivity",
        action="android.intent.action.VIEW",
        data_uri="plektra://setting/variations.email_shortcuts",
        extras={"from_qa": True},
    )

    results = run_chord_batch(controller, [trial], overlay=overlay)  # type: ignore[arg-type]

    assert len(controller.teleports) == 1
    assert controller.teleports[0] == {
        "package": "rocks.pkb.plektra.qa",
        "activity": "rocks.pkb.plektra.SettingsActivity",
        "action": "android.intent.action.VIEW",
        "data_uri": "plektra://setting/variations.email_shortcuts",
        "extras": {"from_qa": True},
    }
    assert controller.focused == 0
    assert len(results) == 1
    assert results[0].passed is True
    assert results[0].observed == "email_toggle_off"
    assert results[0].accuracy == 1.0
