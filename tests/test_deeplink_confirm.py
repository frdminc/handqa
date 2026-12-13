"""Tests for direct deep-link navigation (action/data_uri/extras) and verify_mode='confirm'."""

from __future__ import annotations

from pathlib import Path

from handqa.hitl_runner import ChordTrial, _setup_of, plan_trials, read_suite, run_chord_batch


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


def test_pending_fieldless_confirm_does_not_borrow_editor_setup() -> None:
    controller = _FakeController()
    overlay = _FakeOverlay(["done", "done"])
    editor = ChordTrial(
        number=1, phase="mixed", prompt="Type a word.", expect="word",
        package="example.app", activity=".Editor", resource_id="example.app:id/body",
        click_resource_id="example.app:id/new",
    )
    confirm = editor.model_copy(update={
        "number": 2, "prompt": "Check the setting.", "verify_mode": "confirm",
        "resource_id": None, "click_resource_id": None,
    })

    planned = plan_trials([editor, confirm], lambda trial: trial.number == 1)
    assert planned[0].start_resource_id is None
    assert planned[0].click_resource_id is None
    setup = _setup_of([editor, *planned], 1)
    results = run_chord_batch(controller, [setup], overlay=overlay)  # type: ignore[arg-type]
    assert results[0].passed
    assert controller.focused == 0


def test_setup_selectors_stay_with_their_activity() -> None:
    editor = ChordTrial(
        number=1, phase="mixed", prompt="Type a word.", expect="word",
        package="example.app", activity=".Editor", resource_id="example.app:id/body",
        click_resource_id="example.app:id/new", data_uri="example://editor",
    )
    settings = ChordTrial(
        number=2, phase="mixed", prompt="Type the search query.", expect="query",
        package="example.app", activity=".Settings",
    )

    planned = plan_trials([editor, settings], lambda trial: trial.number == 1)
    for setup in (planned[0], _setup_of([editor, settings], 1)):
        assert setup.activity == ".Settings"
        assert setup.resource_id is None
        assert setup.start_resource_id is None
        assert setup.click_resource_id is None
        assert setup.data_uri is None


def test_setup_inherits_a_complete_target_from_a_compatible_peer() -> None:
    trial = ChordTrial(phase="mixed", prompt="Check the setting.", expect="ok",
                      verify_mode="confirm", package="example.app")
    settings = trial.model_copy(update={"activity": ".Settings", "data_uri": "example://settings"})
    partial = trial.model_copy(update={"data_uri": "example://unrelated"})
    other_app = settings.model_copy(update={"package": "example.other", "activity": ".Other"})

    setup = _setup_of([settings, partial, other_app, trial], 3)
    assert (setup.package, setup.activity, setup.data_uri) == ("example.app", ".Settings", "example://settings")
