"""Tests for translucent overlay bar user notes (protocol parsing, queue, runner, recording)."""

from __future__ import annotations

import base64
from pathlib import Path

from handqa.button_bar import ButtonBar, decode_note, parse_entry, parse_line
from handqa.hitl_runner import ChordTrial, run_chord_batch


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def test_parse_line_and_entry_decode_user_notes() -> None:
    sample = "T6 stayed on English layout — tapped a twice -> aa\n(no ä) 😀"
    encoded = _b64(sample)
    raw = f"11-29 14:12:01.123 10234 1000 1001 I QAOVERLAY: QAOVERLAY note={encoded} seq=14"

    assert parse_line(raw) == ("note", sample)
    assert parse_entry(raw) == (10234, 14, "note", sample)
    assert decode_note("!!!not-base64!!!") is None
    assert parse_line("QAOVERLAY note=   seq=1") is None


def test_button_bar_accepts_notes_with_uid_and_seq_and_clears_on_shown() -> None:
    bar = ButtonBar("SER", shell=lambda _args: "")
    bar._uid = 10234
    bar._fresh = False
    bar._high = 5

    # Wrong uid is rejected
    bar._accept(99999, 6, "note", "spoofed")
    assert bar.drain_notes() == []

    # Stale seq is rejected
    bar._accept(10234, 5, "note", "replayed")
    assert bar.drain_notes() == []

    # Valid notes queue in order without touching buttons
    bar._accept(10234, 6, "note", "first note")
    bar._accept(10234, 7, "note", "second note")
    assert bar.pressed() is None
    assert bar.drain_notes() == ["first note", "second note"]
    assert bar.drain_notes() == []

    # New card shown clears leftover notes from previous card
    bar._accept(10234, 8, "note", "stale note")
    bar._accept(10234, 9, "state", "shown")
    assert bar.drain_notes() == []


class _FakeOverlayWithNotes:
    def __init__(self, steps: list[tuple[list[str], str | None]]) -> None:
        self._steps = list(steps)
        self._pending_notes: list[str] = []

    def show(self, _text: str, _buttons: tuple[str, ...]) -> None:
        pass

    def drain_notes(self) -> list[str]:
        if self._steps:
            notes = self._steps[0][0]
            self._steps[0] = ([], self._steps[0][1])
            return notes
        return []

    def pressed(self) -> str | None:
        if not self._steps:
            return None
        _notes, btn = self._steps.pop(0)
        return btn

    def show_wait(self, *_args: object, **_kwargs: object) -> None:
        pass


class _FakeController:
    def __init__(self) -> None:
        self.device = object()

    def teleport_to_activity(self, *_args: object, **_kwargs: object) -> None:
        pass


def test_run_chord_batch_attaches_notes_to_trial_result_and_callback() -> None:
    overlay = _FakeOverlayWithNotes([
        (["Space was held but overlay permission dialog popped up"], None),
        (["Dismissed dialog and retried"], "done"),
        ([], "done"),  # end card
    ])
    recorded_notes: list[tuple[int, str]] = []
    trial = ChordTrial(
        prompt="Test screen trackpad and tap Done.",
        expect="ok",
        verify_mode="confirm",
        package="rocks.pkb.plektra.qa",
        activity="rocks.pkb.plektra.SettingsActivity",
    )

    results = run_chord_batch(
        _FakeController(),  # type: ignore[arg-type]
        [trial],
        overlay=overlay,  # type: ignore[arg-type]
        on_note=lambda num, text: recorded_notes.append((num, text)),
    )

    assert len(results) == 1
    assert results[0].passed is True
    assert results[0].notes == [
        "Space was held but overlay permission dialog popped up",
        "Dismissed dialog and retried",
    ]
    assert recorded_notes == [
        (1, "Space was held but overlay permission dialog popped up"),
        (1, "Dismissed dialog and retried"),
    ]
