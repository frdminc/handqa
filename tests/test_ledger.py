"""Passed trials are remembered, so a rerun only does what is left."""

from types import SimpleNamespace

from handqa import ledger as ledger_mod
from handqa.ledger import Ledger, final_video, ime_build, trial_key


def _trial(prompt="a: hello", expect="hello", phase="one"):
    return SimpleNamespace(prompt=prompt, expect=expect, phase=phase, verify_mode="text", sentinel="\n")


def _ledger(tmp_path, build="b1"):
    return Ledger("smoke", build, root=tmp_path / "state", clips=tmp_path / "clips")


def test_a_passed_trial_is_not_pending_but_an_edited_one_is(tmp_path):
    first, second = _trial(), _trial("b: 42", "42")
    ledger = _ledger(tmp_path)
    ledger.record(first, "hello", None)
    assert ledger.pending([first, second]) == [second]
    assert trial_key(first) != trial_key(_trial(expect="Hello"))
    assert _ledger(tmp_path).passed(first)  # it survives a new process


def test_a_new_keyboard_build_retests_everything(tmp_path):
    first = _trial()
    _ledger(tmp_path, "b1").record(first, "hello", None)
    assert _ledger(tmp_path, "b2").pending([first]) == [first]


def test_final_video_joins_passed_clips_in_suite_order_and_names_the_rest(tmp_path):
    a, b, c = _trial("a"), _trial("b"), _trial("c")
    ledger = _ledger(tmp_path)
    for trial in (a, c):
        clip = ledger.clip_path(trial)
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_bytes(b"x")
        ledger.record(trial, "ok", clip)
    ledger.record(b, "ok", None)  # passed without a clip: no video of it
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        (tmp_path / "final.mp4").write_bytes(b"v")
        return SimpleNamespace(returncode=0)

    written, missing, no_clip = final_video(ledger, [a, b, c], tmp_path / "final.mp4", fake_run)
    assert written and missing == []  # b passed: it is not "still to pass", only without a clip
    assert no_clip == [b]
    listing = calls[0][calls[0].index("-i") + 1]
    assert listing.endswith("clips.txt")


def test_every_clip_gets_one_size_one_rate_and_an_audio_track(tmp_path):
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        if cmd[0] == "ffprobe":
            return SimpleNamespace(stdout="" if no_audio else "1\n", returncode=0)
        (tmp_path / "c.mp4").write_bytes(b"v")
        return SimpleNamespace(returncode=0)

    for no_audio in (True, False):
        calls.clear()
        assert ledger_mod.cut_clip(tmp_path / "raw.mkv", 1.0, 3.0, tmp_path / "c.mp4", fake_run)
        cut = calls[-1]
        vf = cut[cut.index("-vf") + 1]
        assert "scale=1600:1200" in vf and "pad=1600:1200" in vf and "fps=30" in vf
        assert ("anullsrc" in " ".join(cut)) is no_audio  # silence is added only when the source has no audio
        assert "-c:a" in cut


def test_ime_build_reads_the_package_of_the_current_keyboard():
    def fake_run(cmd, **_kwargs):
        if "input_method" in cmd:
            return SimpleNamespace(stdout="      mCurId=rocks.pkb.plektra.djb/.Svc\n")
        return SimpleNamespace(stdout="    versionCode=9 minSdk=26\n    versionName=1.2\n    lastUpdateTime=2026-11-24 10:00:00\n")

    build = ime_build("serial", fake_run)
    assert build.startswith("rocks.pkb.plektra.djb ") and "lastUpdateTime=2026-11-24 10:00:00" in build
    assert ledger_mod.ime_build("serial", lambda *a, **k: SimpleNamespace(stdout="")) == ""


def test_ime_build_reads_android_17_cur_ime_id():
    def fake_run(cmd, **_kwargs):
        if "input_method" in cmd:
            return SimpleNamespace(
                stdout=(
                    "      mCurImeId=rocks.pkb.plektra.djb/"
                    "rocks.pkb.plektra.inputmethod.PhysicalKeyboardInputMethodService\n"
                ),
                returncode=0,
            )
        return SimpleNamespace(
            stdout="    versionCode=9 minSdk=26\n    versionName=1.2\n    lastUpdateTime=2026-11-24 10:00:00\n",
            returncode=0,
        )

    build = ime_build("serial", fake_run)
    assert build.startswith("rocks.pkb.plektra.djb ") and "lastUpdateTime=2026-11-24 10:00:00" in build

    def fake_null_run(cmd, **_kwargs):
        if "input_method" in cmd:
            return SimpleNamespace(
                stdout="      mCurImeId=null\n  mActive=true mCurImeId=stale.pkg/.Svc\n",
                returncode=0,
            )
        raise AssertionError("should not query package when mCurImeId is null")

    assert ime_build("serial", fake_null_run) == ""


def test_ime_build_reads_an_explicit_package_without_reading_the_resting_ime():
    def fake_run(cmd, **_kwargs):
        assert cmd[-3:] == ["dumpsys", "package", "example.qa"]
        return SimpleNamespace(stdout="    versionCode=9\n    versionName=1.2\n", returncode=0)

    assert ime_build("serial", fake_run, package="example.qa") == "example.qa versionCode=9 versionName=1.2"
    assert ime_build("serial", lambda *a, **k: SimpleNamespace(stdout="Unable to find package"),
                     package="example.qa") == ""


def test_a_changed_explicit_ime_build_retests_only_its_trials(tmp_path):
    stock = _trial("stock")
    qa = _trial("QA")
    qa.ime = "example.qa/.Keyboard"
    root = tmp_path / "state"
    first_run = Ledger("smoke", "stock v1", root=root, ime_builds={qa.ime: "qa v1"})
    for trial in (stock, qa):
        first_run.record(trial, "ok", None)
    assert first_run.entries[trial_key(qa)]["build"] == "qa v1"

    after_qa_update = Ledger("smoke", "stock v1", root=root, ime_builds={qa.ime: "qa v2"})
    assert after_qa_update.pending([stock, qa]) == [qa]
