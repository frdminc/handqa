English · [Deutsch](README.de.md)

# handqa — guided human-in-the-loop QA harness for Android

Run repeatable, guided human-in-the-loop checks on a real Android developer phone. The host opens a test field, displays and speaks each instruction on a movable translucent overlay bar, records screen + voice + key/touch events, and compares what arrived in the field. Typing and gesture trials always use real input from the person holding the phone; the host prepares fields over [FIRERPA](https://github.com/firerpa/lamda) and `adb`.

`handqa` works with any Android app or keyboard. Optional project profiles add keyboard-specific hooks: see the bundled **[Plektra setup prompt & profile](profiles/plektra/SETUP.md)** (copy-pasteable for an AI agent working on any Plektra branch).

## See it in action

[![Test bench with the translucent QA bar moved over the focused field, and the corresponding keystroke in the terminal panel](media/movable-bar.png)](media/plektra-harness-demo.mp4)

**[Watch the 2:03 Titan 2 Elite demo (MP4)](media/plektra-harness-demo.mp4)**. Seven synthetic typing-bench trials showing host narration, chapters, key/touch annotations, movable bar + QA bubble, Redo, software-keyboard toggle, and the synchronized terminal log.

| Software-keyboard trial | Movable QA bubble |
| --- | --- |
| ![Software keyboard open beneath the guided typing prompt](media/software-keyboard.png) | ![QA bubble near the top of the test bench after being dragged](media/qa-bubble.png) |
| Switch to on-screen typing and check the text in the focused field. | Minimize the bar, move the bubble, and tap it to reopen the controls. |

## Quick start: harness demo

After [one-time setup](#3-one-time-setup) and [installing the overlay APK](overlay-app/README.md#install), run from the repository root:

```bash
just qa-connect
just qa-demo
```

Use overlay **0.4.1 or newer** ([GitHub Releases](https://github.com/frdminc/handqa/releases)) for the full demo. The [demo suite](suites/harness_demo.yaml) uses only the built-in test bench and synthetic text. It shows the movable bar and bubble, redo from a known field state, keyboard-mode switching (when using a profile that supports it, such as `HANDQA_PROFILE=plektra`), field focus, key and touch capture, and the end card. Allow a few minutes for the seven trials. Use an ordinary pace and aim for a **2–6 minute** full recording.

Hold the phone and wait for the start card. Tap **Done** to start recording the screen, spoken prompts, keys, and touches. **No rec** starts without recording. Follow the numbered instructions, including one deliberate **Redo** in T2. On the last card, tap **Done** again to finish and listen for the handback announcement.

Spoken prompts play on the host computer. If another desktop narrator competes with them, mute its announcements for the run.

The terminal prints the paths to the full `handqa-*.mp4` and a separate `harness_demo-final.mp4` assembled from passing clips. Review the **full MP4** to see the redo and the transitions. Repeat with `just qa-demo --record-dir /path/to/demo-output` to keep this run's recording and bench logs in a known location.

### Check the video

```bash
ffprobe -v error -show_entries format=duration:stream=codec_type:chapter=start_time,end_time:chapter_tags=title \
  -of json /path/to/handqa-demo.mp4
```

Confirm the full recording is about 120–360 seconds and has video, audio with the voice enabled, chapters, and a Terminal log subtitle stream with the default panel enabled. Play the file and check that the key and touch band, spoken instructions, redraws, and chapter changes line up. Review the frame and event log for private information before sharing the MP4.

## Contents

1. [What a run looks and sounds like](#1-what-a-run-looks-and-sounds-like)
2. [What you need](#2-what-you-need)
3. [One-time setup](#3-one-time-setup)
4. [Run a suite](#4-run-a-suite)
5. [Read the results](#5-read-the-results)
6. [Write your own suite](#6-write-your-own-suite)
7. [Naming keys](#7-naming-keys)
8. [Use it from an AI agent (MCP)](#8-use-it-from-an-ai-agent-mcp)
9. [If something goes wrong](#9-if-something-goes-wrong)
10. [Develop the harness](#10-develop-the-harness)
11. [Lessons learned on the Titan 2 Elite](#11-lessons-learned-on-the-titan-2-elite)
12. [The test bench](#12-the-test-bench)

## 1. What a run looks and sounds like

| You see or hear | Meaning | You do |
| --- | --- | --- |
| Inverted colors, shade card `Hands off` | The computer is using the screen (opening the app, clearing the field). | Don't touch the phone. |
| The bar says `Wait a few seconds...` and has no buttons | The computer is getting the next step ready. | Wait for the next card. |
| Ordinary colors. The action appears on the bar, is posted to the shade, and is spoken. With `--no-bar`, the shade opens briefly and closes. | Your turn. | Type that action on the phone's keyboard. |
| `Still waiting.` and the action again | Nothing reached the field during the configured quiet interval. | Start typing. A suite can cap the number of reminders. |
| `Done. No more batches: the phone may be used normally.` (end-of-batch card, section 4) | The batch is over, any recording has stopped and the phone's settings are back to normal. | Use the phone as usual. Read the table on the computer. |
| `Wait. Another batch is coming: please leave the phone for now.` (end-of-batch card, section 4) | This batch is over and another one will follow. | Leave the phone alone until its start card appears. |
| The shade card `Swipe away to stop testing` | Always there during a pass. | Swipe it away only to stop testing. The phone then restores its own settings, even if the computer has lost contact. |

The harness keeps the screen on during a pass. When the pass ends (normally, after Ctrl-C, or after a swipe) it puts back color inversion, the screen timeout, stay-awake, and heads-up notifications.

## 2. What you need

1. A Mac or a Linux computer with [`uv`](https://docs.astral.sh/uv/), [`just`](https://just.systems/) and `adb` (Android platform-tools). `uv` downloads Python 3.14 on its own.
2. An Android phone with developer options and USB debugging on, a physical keyboard, and a debuggable Plektra build selected as the keyboard. Debuggable builds let the host read the active key map and keyboard mode.
3. FIRERPA 10.12 running on the phone as the `shell` user, started with a client certificate (`lamda.pem`). No root, no APK.
4. Optional: a voice. [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) through [kokoro-cli](https://pypi.org/project/kokoro-cli/) sounds best and runs offline. Without it the harness uses macOS `say`, or `spd-say` / `espeak-ng` on Linux, or stays silent.
5. The [overlay app](overlay-app/README.md) for the demo and built-in test bench. The separate smoke suite also uses Pinnote (`branislav667.pinnote`).
6. `scrcpy` and `ffmpeg` on the computer, because runs are recorded by default (macOS: `brew install scrcpy ffmpeg`). To run without them, turn recording off (section 4).

## 3. One-time setup

1. Install FIRERPA on the phone over adb. [docs/firerpa-hitl.md section 1](docs/firerpa-hitl.md#1-install-and-configure-the-users-device-over-adb) lists every step: the verified server build, the certificate, the patched driver that lets the keyboard keep working while FIRERPA is connected, and the start command. Keep `lamda.pem` outside the repository. It is a private key.
2. Optionally, install the voice (about 121 MB, once):

   ```bash
   uv tool install --python 3.13 kokoro-cli && kokoro setup && kokoro doctor
   ```

3. Copy `.env.example` to `.env`, run `chmod 600 .env`, and enter your own values. The file is gitignored.

   ```dotenv
   FIRERPA_HOST=192.0.2.10          # the phone's address, or 127.0.0.1 with adb forward
   FIRERPA_PORT=65000
   FIRERPA_CERT=/absolute/path/to/lamda.pem
   FIRERPA_VERSION=10.12
   ADB_TARGET=SERIAL_OR_IP:5555     # a device that `adb devices` lists right now
   # HANDQA_PACKAGE=rocks.pkb.plektra.djb  # active debuggable app ID if it differs from this default
   # HANDQA_VOICE=auto          # auto, kokoro, say, espeak or off
   # HANDQA_VOICE_NAME=af_heart # a Kokoro voice; `kokoro voices` lists them
   # HANDQA_KEYMAP=/path/to/profile.yaml  # key profile, default profiles/plektra/keymaps/titan2-elite-baseline.yaml (section 7)
   ```

   `ADB_TARGET` must name a transport that `adb devices` lists now: the USB serial, or `IP:5555` for wireless adb. A run that drives the screen refuses to start without it.

4. Check the connection:

   ```bash
   just qa-connect
   ```

   It prints the FIRERPA version, uptime, and round-trip time, and fails if the version is not `FIRERPA_VERSION`.

`just qa-prep` sets the phone's three animation scales to 0 and turns on FIRERPA's dialog watchers. It changes phone settings, so run it only when you want that.

## 4. Run a suite

Hold the phone, then:

```bash
just qa-run profiles/plektra/suites/smoke_chords.yaml
```

The computer shows the keymap in use (`keymap: live ...` or `keymap: profile ...`, section 7), a live table and the voice in use (`voice: kokoro`). Follow the signals in section 1. Ctrl-C on the computer stops the pass and restores the phone.

### Record a run to share (on by default)

```bash
just qa-run profiles/plektra/suites/smoke_chords.yaml              # recorded
just qa-run profiles/plektra/suites/smoke_chords.yaml --no-record  # not recorded
```

Every run is recorded unless you turn it off: `--record` is the default and `--no-record` turns it off (over MCP, `record=true` is the default; pass `record=false`). The start card says that the run is recorded and offers to start without recording: press **No rec** on the bar, or type `norec` in the terminal. **Done** or `go` starts the recorded run. On the bar the card reads `Recorded: screen, voice, keys. Done starts. No rec starts without recording.`

A recorded run saves one mp4 in `~/handqa-recordings/` (`--record-dir` or `HANDQA_RECORD_DIR` change it). It needs `scrcpy`, `ffmpeg` and the phone on adb (`ADB_TARGET`); `run` refuses to start without `scrcpy` and `ffmpeg` unless you pass `--no-record`. What is in it:

- The phone's screen (a view-only copy; scrcpy runs with `--no-control`) and the computer's spoken prompts, laid on the audio track at the times they were spoken (the voice is not captured from the speakers).
- A band above the screen: a running timecode on the left; on the right the keys held at that moment (`L-Shift + A`, kernel names such as `ENTER`, d-pad keys included) and the touches (`TOUCH (x, y)`, then `TAP`, `LONG PRESS` or `SWIPE up (x1, y1) to (x2, y2)`; the keyboard's own trackpad is marked `PAD`). Android's "show touches" dots are on while recording and put back afterwards.
- A log panel to the right of the phone: what the terminal shows, in time with the picture (trial prompts, spoken lines, pass or fail, and the keys and touches as they happen). The same lines are also an mp4 subtitle track named "Terminal log" that a player can switch off. `--no-panel` leaves both out (CLI only).
- Chapters, one per trial (the next batch of key presses): inside the mp4, and as `handqa-*.chapters.txt` to paste into a YouTube description (YouTube needs 0:00 first and chapters of at least 10 s, so shorter ones are merged there).

Keys and touches come from the phone's `getevent`; sync with the picture is within about a tenth of a second. The recording shows the whole screen, the status bar and every key the person presses, so it is shared only with their say-so. Do not use it for anything private: turn recording off for that.

### The end of a batch: is the phone free?

Every batch you started ends with one of two messages, however it ended (completed, stopped, or failed after your start):

| Message | When |
| --- | --- |
| `Done. No more batches: the phone may be used normally.` | The default. Also every time you press **Stop** or swipe the stop card away. |
| `Wait. Another batch is coming: please leave the phone for now.` | The batch was run with `--more-coming` (over MCP, `more_coming=true`) and you did not stop it. |

It comes after the phone is no longer filmed and its settings are restored; the computer may still be writing the video. It is shown on the bar for 10 seconds, without buttons, so touches go through (without the bar app, the notification shade opens for 10 seconds instead); it stays in the shade as a notification (tag `handqa-state`); and it is said out loud. It replaces the spoken `Testing finished.` of earlier versions.

When the next batch posts its start card, the old notification changes to `A test batch is starting. Follow the cards on the screen.` A batch that is never started puts the notification back to **Done** or **Wait** (by its own `--more-coming`) without a sound.

If the promised batch will not run, release the phone. This sends the **Done** message:

```bash
just qa-run profiles/plektra/suites/smoke_chords.yaml --more-coming   # another batch follows: "Wait"
just qa-release                                      # it will not run after all: "Done"
```

`just qa-release` is `handqa release`; an agent calls the MCP tool `release_phone`. It is refused while a run is driving the phone, and exits 1 if the notification could not be posted. A run that is refused before its start card (a bad suite, no recorder, a locked phone) does not change an earlier **Wait** card, so release the phone if you give up on it.

### Remembered passes, one run per phone, stopping a run

- **Ledger.** A trial that passed on the installed Plektra build is not run again (`run --redo` runs everything). Each pass is written to `~/.local/state/plektra-qa/ledger/<suite>.json` the moment the trial passes, so a kill, Ctrl-C or crash loses nothing; in a recorded run the clip is attached afterwards, and a recorded pass whose clip cannot be cut does not count. **◀ Prev** on the bar (below) withdraws a pass again, and so does **Redo** where it replays an earlier trial. A phase is skipped only when all its trials passed; otherwise its pending trials run, the first of them with the phase's setup (app, activity, click, and the field to start in; a trial that names no field still reads whichever field has the focus) and, for a trial that keeps the field (`clear_field: false`), the trial before it. Trial numbers (log, table, chapters, `import --passed`) are the numbers in the suite. The ledger key hashes the prompt as written in the YAML, so a different keymap does not re-key it; older entries are still found. For a trial with an explicit `ime` on the phase or trial, the ledger uses the installed build of that IME package. Other trials use the resting keyboard, which must match `HANDQA_PACKAGE`. The run refuses if it cannot identify a build for any requested keyboard. The end of a run lists "still to pass" and, separately, "passed, no clip".
- **One run per phone.** `~/.local/state/plektra-qa/locks/<phone serial>.lock` is a kernel file lock keyed on `getprop ro.serialno`, so LAN, Tailscale and USB share it. It holds the pid and the child pids (scrcpy, adb, afplay); the next run ends leftovers a killed run left. MCP tools that drive the screen take the same lock.
- **Stopping.** SIGTERM and SIGHUP act like Ctrl-C: the phone is restored, the recording is finished and passes so far are kept (exit code 130).
- **Preflight before go.** The unlock check, the stop card and the foreground check run before you are asked to start. If the lock screen is up, `handqa run` polls ADB every 2 s for up to 900 s (`--wait-unlock`, `0` fails immediately, `<0` waits without limit; standalone `just qa-wait-unlock` / `handqa wait-unlock`) using zero model tokens before showing the start card. Recording starts only after your start, and not at all if you start with **No rec** or `norec`.
- **Optional per-trial keys** in the suite: `expect_ci_first: true` ignores the case of the first letter (for trials that do not test autocapitalization); `fresh: true` always opens a new note first (the one autocap trial).

### Button bar (the default; `--no-bar` uses the shade card)

`just qa-run SUITE` (same as `--bar`) shows a small on-screen bar instead of pulling down the notification shade: a translucent instruction panel with one row of translucent buttons under it (40 dp tall, each a fifth of the bar wide, each in its own color and always in the same place). A matching text does not end a trial; you end it with **Done**, so you can fix a typo first. The batch starts only on the bar's **Done** (or **No rec**, on the start card of a recorded run) or a typed `go` (or `norec`), never on a key or a touch. With `--no-bar`, only a key press (not a touch) or the typed word starts the batch, and a trial with no `timeout_s` ends after 20 s without a key once typing began.

Drag the instruction to reposition the bar. Tap **−** to minimize it to a bubble. Drag the bubble to move it, or tap **QA** to expand it. Drag the bubble to the **×** at the bottom of the screen to dismiss it. Dismissing an active trial stops the batch. The bar stays put as instructions change.

| Button | Color | Where | What it does |
| --- | --- | --- | --- |
| **Done** | green | every trial, start card, end card | Ends the trial: the field is read and scored. |
| **Redo** | purple | every trial, reset-failed card | Drops this attempt and runs the same trial again from its starting state. |
| **◀ Prev** | blue | every trial after the first, end card | Goes back to the previous trial and runs it again. |
| **Next** | gray | every trial, reset-failed card | Skips the trial (recorded as skipped). |
| **Stop** | red | every trial, reset-failed card | Ends the batch. |
| **No rec** | brown | start card of a recorded run | Starts without recording. |

- **Redo** (this trial) records no result for the attempt you drop, then puts the starting state back and runs the trial again. In a recorded run the video keeps the dropped attempt, marked in the log panel as not counting; no clip is cut from it.
- **◀ Prev** withdraws the previous trial's result (also a pass already in the ledger), drops whatever was typed in the current trial, restores the previous trial's starting state and runs it again.
- **Starting state.** What a redo puts back:
  1. The app and screen are opened as at the start. In a phase with a "new note" button (`click_resource_id`) a trial that clears its field gets a **new note**, so nothing typed anywhere in the old one remains. Elsewhere the trial's field is cleared, and so is every other text field on the screen that changed during the run (the title that Tab moved to, say).
  2. The focus returns to the field the trial started in (also for a trial that names no field).
  3. The clipboard gets back what it held when the trial began (a `verify_mode: clipboard` trial begins with it empty).
  4. A trial that keeps the text (`clear_field: false`) after another trial of its phase: **both run again**, because the computer never types. The run goes back to the trial that fills the field, and the results from there on are withdrawn. With no earlier trial to replay, the field must still read as it did at the start; only clearing can put it back.
- **Reset failed card.** If the starting state cannot be restored, the bar says `Reset failed: …. Fix the screen by hand, then Redo. Next skips this trial.` with **Redo**, **Next** and **Stop**.
- **A normal trial start** keeps old text out of the way too. In a phase with a "new note" button, a trial that clears its field gets a new note when it is the first of its phase in the run, when another field was left changed, or with `fresh: true`. Elsewhere changed fields are cleared where possible.
- **Wait card.** A tap on any button turns the card into `Wait a few seconds...` at once, with no buttons, so a button cannot be pressed twice. It stays until the next card, lets touches through to the app behind it, and is also shown when a trial ends without a tap. The bar is hidden only after the end-of-batch card (above) or when the batch is interrupted before its start.
- **End card.** After the last trial the bar says `All trials done. ◀ Prev redoes the last one. Done finishes.` and shows **Done** and **◀ Prev** for up to 60 s. **Done** or silence finishes the batch. A batch that was stopped, or never started typing, ends without this card. The end-of-batch card (above) follows in every case.
- **A field that cannot be read** (for example while the focus moves) does not end a trial while the bar is in use; the terminal says `field unreadable (…), still waiting`. If the field is still unreadable when you press **Done**, the trial fails with `field lost`; **◀ Prev** on the next card retries it, or press **Redo** before **Done**. Without the bar, a trial fails with `field lost` after the field has been unreadable for 10 s (at once if it is already unreadable when the trial starts).

The bar is a companion app (`--bar-package`, default `dev.hitlbar.overlay`; it needs the draw-over-apps permission). The host talks to it by `am broadcast -a <package>.SHOW|HIDE` and reads the answers from logcat lines with tag `QAOVERLAY` (`shown`, `hidden`, `button=done|norec|retry|redo|next|stop`; `retry` is **Redo**, `redo` is **◀ Prev**). If the bar does not report `shown` within 5 s, the host hides it and tries once more (Android may have restarted the idle app), then the trial fails with a clear error. Any app can write to logcat, so the host trusts only lines from the bar app's own uid (read with `pm list packages -U --show-versioncode`, which also gives the app's version; it refuses to start if the app is not installed), only lines from the phone's current time on, and only lines whose `seq` is higher than every one accepted before (the counter may restart at 1 after a hide, when Android restarted the app). The app is in `overlay-app/` (see its README); the host side is in `handqa/button_bar.py`.

**Install** (once per phone, and again after the app changes; a developer device only, since the app draws over other apps and takes broadcasts from adb): download the latest `hitl-button-bar-*.apk` and `.sha256` from [GitHub Releases](https://github.com/frdminc/handqa/releases) (or build locally with `gradle -p overlay-app assembleDebug`), then:

```bash
adb install -r hitl-button-bar-<sha8>.apk
adb shell appops set dev.hitlbar.overlay SYSTEM_ALERT_WINDOW allow   # or: Settings, Apps, HITL button bar, Display over other apps
```

**An older app** (before version 0.2.0) still works with this harness, with less: there is no **Redo** button (the reset-failed card then has only **Next** and **Stop**), **◀ Prev** is labelled **Redo last**, the wait card appears only when the computer sends it, and it blocks touches on the strip it covers. Install the current app.

**Smoke test** (a human with the phone in hand): in one terminal run `adb logcat -s QAOVERLAY:I`, in another:

```bash
adb shell am broadcast -a dev.hitlbar.overlay.SHOW -p dev.hitlbar.overlay --es text "Smoke test: press Done" --es buttons done,next,stop
adb shell am broadcast -a dev.hitlbar.overlay.HIDE -p dev.hitlbar.overlay
```

Expected: after the first command the bar appears at the top below the status bar, the keyboard of any open text field stays up, and logcat prints `QAOVERLAY shown seq=1`. Press Done: `QAOVERLAY button=done seq=2` (Next and Stop print `button=next` and `button=stop`). After the second command the bar is gone and logcat prints `QAOVERLAY hidden seq=3`. Without the permission the first command prints `QAOVERLAY error=no-permission seq=1` instead and nothing appears.

## 5. Read the results

Each trial is a row: the prompt, the expected text, what the field held, pass or fail, accuracy, words per minute, and the gap since the previous trial. A failed run exits 1 and prints one `fail` line per failed trial. Trials on the test bench also report the keys pressed and who made a difference, and a person's typing error is counted apart (section 12).

Errors you may see:

| Error | Meaning |
| --- | --- |
| `stopped from the phone` | You pressed Stop, swiped away the stop card, or dropped the QA bubble on the bottom ×. Later trials do not start. |
| `never started after the spoken prompts` | Nothing was typed after the action and every reminder. Later trials do not start. |
| `stop card did not appear` | The phone never listed the stop card. This is a harness problem, not your swipe. |
| `click target not found: …` / `input field not found` | The app was not on the expected screen. Check the suite's `package`, `activity` and `resource_id`. |
| `could not leave the open note: …` | Back did not close the old note before a new one. Close it by hand, then **Redo**. |
| `field not restored: …` / `the start field needs the text …` | A redo could not put a field back (the computer only clears, it never types). Fix it by hand, then **Redo**, or **Next**. |
| `Unlock the phone once. The harness will not enter a PIN.` | The lock screen stayed up past `--wait-unlock` (or `--wait-unlock 0` was passed). Unlock it and run again. |

The typing time (and WPM) runs from your first key to the match, so a slow start does not lower your WPM.

## 6. Write your own suite

A suite is YAML. Settings at the top apply to every trial, and a phase or a trial can override them:

```yaml
name: my_suite
# timeout_s: 60      # optional: seconds of quiet before a trial ends; by default a trial waits without limit
sentinel: "\n"         # a trailing Enter also counts as done
start_wait_s: 10       # quiet seconds before the action is said again
# max_reprompts: 3   # optional; by default the action is repeated until the person starts
phases:
  - name: notes
    resource_id: branislav667.pinnote:id/pin_text
    trials:
      - prompt: "punctuation: a, b."             # shown on the computer
        shade: "Type a, b."                      # shown on the phone
        speak: "Type: a, comma, space, b, period."  # said out loud
        expect: "a, b."
        package: branislav667.pinnote
        activity: branislav667.pinnote.NotesActivity
        click_resource_id: branislav667.pinnote:id/notes_fab
      - prompt: "<Ctrl+A>, then <Ctrl+C>"      # keys are tokens, see section 7
        shade: "Press <Ctrl+A>, then <Ctrl+C>"
        expect: "a, b."
        verify_mode: clipboard   # check the clipboard instead of the field
        clear_field: false       # keep the text from the previous trial
```

All trial fields: `prompt`, `expect`, `expect_ci_first`, `verify_mode` (`text` or `clipboard`), `sentinel`, `timeout_s`, `shade`, `speak`, `start_wait_s`, `max_reprompts`, `package`, `activity`, `resource_id`, `text_hint`, `start_resource_id`, `click_resource_id`, `clear_field`, `fresh`, `cue_on_device` (the phone beeps too), `software_keyboard` (`hidden` by default, or `shown`), and for the test bench `probe_field` and `prefill` (section 12).

`resource_id` is the field a trial reads. `start_resource_id` is the field to focus (and clear) when a trial starts that names none: such a trial reads whichever field has the focus, so it still works after a key such as Tab moves it. `profiles/plektra/suites/tab_first_letter.yaml` is an example: three tries of Tab, then typing, on the test bench (section 12).

The bar, notification shade, voice, and terminal use the original suite numbers (`T1`, `T2`, …), including on retries or runs that skip earlier passes. The harness checks Plektra's software keyboard mode and Android's IME window after each trial and before a trial that needs the full keyboard shown. Use `software_keyboard: shown` when the trial requires the on-screen keys.

**At most three times the same action.** A person is not asked to do the same thing over and over (djbclark, 2026-11-25: "10 times is too many times to have a human do the same thing unless we really think that is neccisary. Limit to 3 max on a regular basis."). A suite that asks for the same action more than 3 times is refused before anything touches the phone. The same action is the same instruction on the phone (`shade`, else `prompt`), or the same spoken instruction (`speak`, else that one) with the same `expect`. Numbering such as `try 2 of 10` does not make it a new action, and neither does putting it in another phase.

Cut the repeats, or let a script drive the timing. Only if more tries are really necessary, say why at the top of the suite, in at most 80 characters. The start card then shows `Repeats on purpose: …` on the phone and in the terminal:

```yaml
repeat_reason: "a timing race that hits about one try in five"
```

Tips:

1. Spell symbols out in `speak`. A voice reads `,` and `.` as pauses. Write keys as tokens (`<Ctrl+A>`), never as bare names: section 7.
2. Find resource ids with the MCP tool `inspect_ui_fast`, or `adb shell uiautomator dump` with FIRERPA stopped (section 11, item 6).
3. Open an app's exported launcher activity, then click into the editor with `click_resource_id`. Activities that are not exported cannot be started directly.
4. Avoid search boxes as targets: Enter submits them.
5. Say “space” when you want a space. Use a clear word such as “plum” for sample text. If a trial calls for an arrow, give the keyboard chord as well. For Plektra’s default Ctrl layer, use `<Ctrl+E>` for Up, `<Ctrl+S>` for Left, `<Ctrl+D>` for Down, and `<Ctrl+F>` for Right.

## 7. Naming keys

On the Titan 2 Elite a key press goes through three layers:

1. The printed keycap, what is engraved on the key.
2. The vendor remap (Settings, Shortcut keys, Key setting; the vendor package `com.agui.shortcutsettings`). It rewrites a key before any app sees it.
3. Plektra's own remap (the hardware key remap, for example "Swap right Shift and Enter").

So "press Ctrl+A" is ambiguous: the key that does Ctrl may be Fn, Alt, or something else, depending on both remaps. The harness therefore gives every key instruction a person sees or hears in two versions:

1. The "your" version, `your Ctrl`: whichever key currently does Ctrl after both remaps.
2. A keycaps version, `Keycaps: hold Fn, tap A.`: what to press judging only by the printed glyphs.

Plain quoted text, such as `type "42"`, still means characters to produce by any means. Use double quotes for exact UI labels, such as `Tap "Swap right Shift and Enter"`. Use key tokens for physical key presses.

**Write keys as tokens.** In a suite's `prompt`, `shade` and `speak`, put each key or chord in angle brackets and name the function, not the keycap:

| Write | Meaning |
| --- | --- |
| `<Ctrl+A>` | A chord: hold the key that does Ctrl, tap the key printed A. Letters and digits are keycaps of that letter. |
| `<Tab>`, `<Enter>`, `<Backspace>`, `<Shift+Tab>` | A single key, or a chord. Names: Ctrl, Shift, Alt, Meta, Sym, Fn, Tab, Enter, Backspace, Delete, Esc, Space, Back, Home, Recent, Media (Control, Return, Del and Escape also work; case does not matter). |
| `<Ctrl+A>, then <Ctrl+C>` | A sequence is separate tokens, in order. |
| `<Tab\|Enter>` | Either key will do (write a plain `|` in the suite). |

The harness turns `Press <Ctrl+A>, then <Ctrl+C>` into three texts. With the test baseline keymap:

| Where | Text |
| --- | --- |
| Screen (the table on the computer) | `Press your Ctrl + A, then your Ctrl + C. Keycaps: hold Fn, tap A; then hold Fn, tap C.` |
| Shade (the phone's notification, kept short) | `Press your Ctrl + A, then your Ctrl + C. Keycaps: Fn+A, then Fn+C.` |
| Spoken (words only, because the voice reads symbols as pauses) | `Press your Control plus letter A, then your Control plus letter C. By keycaps, hold the key printed F N, tap letter A. Then hold the key printed F N, tap letter C.` |

The screen and spoken texts also say where a key is when the profile knows it (`left ⇧ (in the bottom left corner of the keyboard)`). A trial that uses a token gets all three texts filled in from `prompt`, `shade` and `speak` (the spoken text comes from `speak`, else `shade`, else `prompt`). Do not write the keycaps line yourself.

**The harness refuses a suite** (or an MCP trial list) when:

1. A key name stands bare outside a token: `Ctrl`, `Control`, `Alt`, `Shift`, `Fn`, `Sym`, `Tab`, `Enter`, `Return`, `Backspace`, `Del`, `Delete`, `Esc`, `Escape`, `Meta`, `Home`, `Back` or `Recent`, in any case. The error names the field and suggests the token. A few ordinary phrases are allowed (`home screen`, `back to`, `come back`, `return to`, `new tab`; the list is `ALLOWED_PHRASES` in `handqa/keys.py`).
2. A token is malformed or names no key (`<Foo>`).
3. A token cannot be resolved to a keycap, for example `<Esc>` on a phone with no key that does Escape. The error names the token. There is never a one-version fallback.

**Where the keymap comes from.** `handqa run` and `render` print `keymap: ...` at the start, like `voice: kokoro`.

1. With `ADB_TARGET` set, the keymap is read from the phone, read-only: the vendor layer from `adb shell getprop` (`persist.sys.agui_programmable_<key>_key`) and Plektra's layer from its preferences (`adb exec-out run-as <package> cat shared_prefs/plektra_prefs.xml`, which needs a debuggable build; the package is `HANDQA_PACKAGE`, default `rocks.pkb.plektra.djb`). If Plektra's layer cannot be read, the profile's rules stand in and the output says so.
2. Otherwise, or with `HANDQA_KEYMAP_SOURCE=profile`, it comes from a profile: [profiles/plektra/keymaps/titan2-elite-baseline.yaml](profiles/plektra/keymaps/titan2-elite-baseline.yaml) (the factory keycaps, the vendor test baseline and the "Swap right Shift and Enter" setting), or the file named by `HANDQA_KEYMAP=/path/to/profile.yaml`. Copy the baseline to describe another phone or another remap.
3. If the live read and the profile disagree, the live read wins, and the output lists the differences. `HANDQA_KEYMAP_SOURCE=live` insists on the phone and fails if it cannot be read.

The keymap is read once at the start. Change a key setting during a run and the texts are stale; run again.

**Try it, or write a question card.** `just qa-keys "<Ctrl+A>, then <Ctrl+C>"` (or `handqa render "..."`; add `--json` for one JSON object) prints the screen, shade and spoken versions without driving the phone. An agent that asks a person to press keys outside a suite (a device-walk question card) should paste the screen version from here instead of writing key names by hand.

## 8. Use it from an AI agent (MCP)

Agents that load skills can start with the [handqa agent skill](skills/handqa/SKILL.md).

`just qa-mcp` serves the MCP server `handqa-mcp` on stdio. Tools:

| Tool | Does |
| --- | --- |
| `device_status` | FIRERPA version, uptime, round-trip time. |
| `teleport_and_prep_input` | Open an activity and focus and clear a field (behind the screen gate). |
| `inspect_ui_fast` | The screen's UI tree, optionally with a JPEG screenshot. |
| `execute_ui_action` | One click or key press on a selector (behind the screen gate). |
| `request_human_chord_batch` | Run trials (a JSON list of trial objects) with a person typing, and return the report. It blocks until the person is done. The run is recorded by default (`record=true`, section 4); tell the person first and pass `record=false` if they decline. The same action at most 3 times, unless `repeat_reason` says why (section 6). `more_coming=true` tells the person at the end to wait for another batch (section 4). |
| `release_phone` | Tell the person that no more batches are coming and the phone may be used normally (section 4). |

Rules for agents:

1. Start a run only when the person has asked and is holding the phone. Tell them first what they will see and hear.
2. Never type for the person (`set_text` types through FIRERPA, not the keyboard).
3. Never change the active input method, and never `am force-stop` or `am start -S` the Plektra package. Android would switch keyboards.
4. Do not click dialogs the harness has not seen before, press Back, or change Do Not Disturb.
5. Name keys with tokens (`<Ctrl+A>`) in trial lists and in questions to the person: `just qa-keys "<Ctrl+A>"` prints the two-version text to paste (section 7).
6. Recording (section 4) is on by default. Before every batch, tell the person that the screen, the voice and every key will be recorded, and offer to turn it off; if they decline, pass `--no-record` (CLI) or `record=false` (`request_human_chord_batch`). With `human_said_go=true` there is no start on the phone, so settle recording with them in chat first. Their answer covers that run only. Tell them where the file lands.
7. A human batch never starts on its own. Every new batch posts its instruction on the phone (on the button bar, or on the notification shade without it), prints it in the terminal and speaks it, then waits for the person's start: **Done** on the bar (without the bar, a key press on the phone; a touch never starts it), or `go` typed in the terminal. A recorded batch can also be started without recording: **No rec** on the bar, or `norec` typed in the terminal. The start instruction is read at 1.5x, and nobody has to wait for it: the person's start cuts the voice at once. Typing keeps the current instruction playing so the person can follow it as they hear it. A new spoken instruction replaces the previous one. During a trial **Done**, **Next** or **Stop**, and on the end card **Done** or **◀ Prev**, can cut the spoken line too. A timeout ends the run with `refused: not started`; it never starts the batch. Recording starts only after the start. If the person has just told you go in chat, pass `human_said_go=true`; the card and voice still run first. No run, overlay check or smoke script bypasses this gate (`handqa/start_gate.py`).
8. Before blaming the keyboard, repeat a failure in a **separate app**, so that an app's own bug is ruled out (djbclark, 2026-11-25: "In cases like this we should always try again in a seperate app to make sure we are not running into an app bug."). Until then, report it as seen in that one app only. `profiles/plektra/suites/tab_first_letter.yaml` repeats a first letter lost after Tab on the test bench (section 12). The bench is an instrument that shows where a letter went; it does not replace the retry in a real app. A trial result with `fault: typo` is the person's typing error: never report it as a keyboard failure.
9. Ask a person for the same action at most 3 times in a batch (section 6). `repeat_reason` is for the rare case that really needs more; it is not a way past the check.
10. Tell the person the truth about what comes next: pass `--more-coming` (CLI) or `more_coming=true` only when you will start another batch right after, and run `just qa-release` or call `release_phone` if you then do not.
11. Aim each batch at about 10 minutes of continuous human work: collect the pending checks into one suite rather than asking for a start several times for short runs (djbclark, 2026-11-25). Rule 9 still limits repeats of one action. Where you can, check a new step without the person first, so a design error does not waste the batch.
12. Never make the person hunt for a screen, setting, or feature (djbclark, 2026-11-29). Whenever a step needs a specific screen or setting, open it directly from the harness (using `action`, `data_uri`, and/or `extras` on the phase or trial — e.g. a deep-link URI — and `verify_mode: confirm` for non-typing UI checks) whenever supported. Whenever the person must still navigate inside an app, include the exact verified on-screen menu path and/or the exact search query to type into the in-app search box in both the prompt and shade card — never vague or guessed menu names. Verify deep links and menu paths before starting the batch.

[docs/firerpa-hitl.md](docs/firerpa-hitl.md) is the full specification. It is written as a build prompt for an agent.

## 9. If something goes wrong

Restore the phone by hand if a pass died while the colors were inverted. These are the Titan 2 Elite's defaults; use your phone's own values:

```bash
adb -s "$ADB_TARGET" shell settings put secure accessibility_display_inversion_enabled 0
adb -s "$ADB_TARGET" shell settings put system screen_off_timeout 120000
adb -s "$ADB_TARGET" shell svc power stayon false
adb -s "$ADB_TARGET" shell settings put global heads_up_notifications_enabled 1
```

1. No sound: run `kokoro doctor`, or set `HANDQA_VOICE=say` (Mac) or `espeak` (Linux).
2. The voice says the wrong thing for a symbol: add a `speak` line to that trial.
3. Spoken phrases are cached in `~/.cache/handqa/voice/`. Delete the folder to render them again.

To inspect the visible resource IDs, run `just qa-ui --all` from the repository root on the authorized test phone. With the phone holder's go-ahead, `just qa-ui --click RESOURCE_ID` taps a control by its full package-qualified ID. Use the IDs reported by the installed build. [Upstream PR #230](https://github.com/pkb-rocks/plektra/pull/230) proposes shared, locale-independent selectors for the keyboard toolbar's emoji button and the full emoji picker's search controls.

## 10. Develop the harness

```bash
uv run --python 3.14 pytest tests -q
```

The tests use fakes and need no phone.

| File | Role |
| --- | --- |
| `handqa/hitl_runner.py` | Suite loading, the trial loop, scoring, reminders. |
| `handqa/probe.py` | The test bench: reset by intent, its log lines, who made a difference, where a letter got lost. |
| `handqa/start_gate.py` | The start gate: shade card, terminal text and voice, then wait for the person's start: **Done** or **No rec** on the bar (a key press without the bar), or `go` or `norec` typed. |
| `handqa/end_state.py` | The end of a batch: the "phone is free" or "another batch is coming" card (bar, notification, voice), and `release`. |
| `handqa/screen_gate.py` | Inverted colors, the shade, stay-awake, the stop card and the phone-side watcher. adb only. |
| `handqa/speech.py` | The voice backends and the phrase cache. |
| `handqa/recording.py` | Screen and voice recording, on by default (scrcpy, ffmpeg), the voice track and the chapters. |
| `handqa/inputlog.py` | Reads the phone's `getevent` and turns it into held keys and tap, long press and swipe text. |
| `handqa/overlay.py` | The band above the video (Pillow) and the chapter files. |
| `handqa/keys.py` | Key tokens, the keymap (live or profile), the renderer and the lint. |
| `handqa/controller.py` | Opening activities, focusing and clearing fields, reading text. |
| `handqa/connection.py` | The certificate-authenticated FIRERPA connection. |
| `handqa/mcp_server.py` / `cli.py` | The MCP server and the `handqa` command. |
| `suites/` | Trial suites. |
| `overlay-app/` | The Android app: the button bar and the test bench. |
| `keymaps/` | Key profiles: factory keycaps plus the vendor and Plektra remaps. |
| [titan2-elite-facts.md](profiles/plektra/titan2-elite-facts.md) | Facts about the test phone: key codes, settings, storage paths. |

## 11. Lessons learned on the Titan 2 Elite

1. This Android build has no `cmd notification cancel`. The harness removes a card by snoozing it, and unsnoozes it before posting it again. A snoozed tag stays hidden even when posted again. The end-of-batch card (`handqa-state`) is therefore never snoozed by the harness: the next batch replaces it by posting the same tag again.
2. `adb shell` splits a multi-word notification title into tag and text unless the whole command is one quoted argument.
3. `svc power stayon true` reads back as `15` (AC, USB, wireless, dock) on Android 16, not `7`. Any non-zero value counts.
4. An overlay window cannot be the "your turn" signal: it needs an install, can take keyboard focus, and Android 12+ blocks touches through it. The notification shade is the trusted surface.
5. Empty Pinnote fields report their hint (`Title`, `Start writing…`) as their text. The harness treats a hint as empty.
6. `adb shell uiautomator dump`, and any tool built on it, fails while FIRERPA is running. Android allows one UiAutomation client at a time and FIRERPA holds it, so the dump prints `Killed` and no XML. Use `inspect_ui_fast` while FIRERPA is up; stop FIRERPA first if you need a plain `uiautomator dump`.
7. Alternatives considered (2026-11-24), none adopted. [Mobile MCP](https://github.com/mobile-next/mobile-mcp) 1.0.19 (Apache-2.0): both of its modes read the screen with `uiautomator dump`, so both fail the same way next to FIRERPA, and its default mode also pushes `mobilecli.dex` to `/data/local/tmp` and may install a DeviceKit agent on the phone. Its text-typing tool would also bypass the keyboard under test. [Vercel UI SDK](https://github.com/vercel-labs/ui): web only (React, Vue, Svelte, Solid, Web Components), no Android. [Mobilerun](https://github.com/droidrun/mobilerun) (MIT): an LLM agent framework that plans its own steps, not a scripted typing harness. [uiautomator2](https://github.com/openatx/uiautomator2) was not tried: it needs the same single UiAutomation slot as FIRERPA and adds nothing it lacks. With FIRERPA stopped, both Mobile MCP modes did list the screen (about 4 s in legacy mode, about 12 s in default mode; plain `uiautomator dump` returned 59 nodes), so the only blocker is the single UiAutomation slot.
8. After stopping FIRERPA, older copies of `firerpa_lifecycle.py` can fail `just start` with `FIRERPA UIAutomation helpers did not start` although the server is up. On Android 16+, `/proc/PID/maps` names the loaded driver `[anon:dalvik-classes.dex extracted in memory from @aab.zip]` rather than the file path. Use `stayturgid` commit [9074d73](https://github.com/djbclark/stayturgid/commit/9074d73766c3502c023e29e8927813a4fd8d147d) or newer so `firerpa_lifecycle.py` matches both forms automatically; with an older controller, finish the swap by hand by copying `overrides/aab.zip.patched` over the active `aab.zip` (temp file, then `mv -f`), killing only the `lamda` processes whose maps contain `@aab.zip`, and waiting for them to respawn so `just status` passes.
9. Android 17 (Titan 2 Elite firmware `V02.00.09`) renamed the active-IME field under `mBindingController:` in `dumpsys input_method` from `mCurId=` to `mCurImeId=`. The harness (`handqa/ledger.py` and `handqa/screen_gate.py`) accepts both start-of-line field names and ignores inline client-state `mCurImeId=` lines when `mCurImeId=null`.

## 12. The test bench

The button bar app (version 0.3.0 or newer, [overlay-app/README.md](overlay-app/README.md)) has a test screen, `dev.hitlbar.overlay.BenchActivity`: nine boxes to Tab between (body, title, plain, email, URL, number, password, search, no suggestions), a header with the current keyboard and the keys pressed, and a live panel of every event. It works with any keyboard. What is typed there, passwords included, goes to the log: type no real secrets.

**In a suite.** A trial on the bench resets it by intent, with no taps on the screen, so a **Redo** starts exactly like the first try:

```yaml
phases:
  - name: bench_example
    package: dev.hitlbar.overlay
    activity: dev.hitlbar.overlay.BenchActivity
    start_resource_id: dev.hitlbar.overlay:id/probe_body   # the box focused at the start
    probe_field: title                                     # the box the trials are about
    prefill: {title: "al"}                                 # optional: starting text per box
    trials:
      - prompt: "<Tab>, then type pha"
        expect: "alpha"                                    # the whole text of the box at the end
```

`probe_field` and `prefill` use the box names `body`, `title`, `plain`, `email`, `url`, `number`, `password`, `search`, `nosuggest`. Without `probe_field` the report is about the box focused at the end. A trial with `clear_field: false` keeps what the boxes hold. The harness reads a password box only as dots, so a password trial cannot pass; its report still shows the real text.

**What each try reports** (terminal, the result's `probe`, and one file per attempt, redone ones included, in `probe/<suite>-<time>/trial-NN-attempt-M.jsonl` below the recordings folder; the last line of a file is the verdict, the lines above it are the bench's):

```text
trial 3 typing: expected 'beta' | box 'eta' | keys ⇥ b e t a | missing 'b' at 1 | KEYBOARD OR APP
trial 3 why: the right keys were pressed, the text differs: changed or lost after the keys
trial 3 layer: 'b' reached the app (seen before the keyboard) and the keyboard sent nothing for it
```

**Who made the difference** (`fault` of a failed trial). The trial's pass or fail stays the raw result.

| `fault` | Said only when |
| --- | --- |
| `typo`: a typing error by the person, **not a keyboard failure** | The box shows exactly what the pressed keys spell, and that is not the expected text: a different, an extra or a swapped key. |
| `keyboard-or-app` | The keys pressed spell exactly the expected text, and the box differs: changed or lost after the keys (autocorrect, auto-capitals, a lost letter). |
| `unknown` | Anything else, for example: no key for a letter reached the app (not pressed, or lost before the app); Alt, Sym, Ctrl or Fn, a held key or a cursor key was used; characters were typed while another box had the focus; only the case differs and Shift was used; the same key twice within 40 ms (perhaps a bouncing key); probe lines are missing; the try was skipped. |

The keys are read by the system's key map. A keyboard layout that maps keys its own way (QWERTZ over QWERTY keycaps, long-press characters) therefore ends in `unknown`, not in blame. **Corrections** (each run of Backspace, what it removed and what was typed next) are listed even when the final text is right, and so is a pass where the keys spell something else (the keyboard corrected it).

**Where a missing letter got to** (`layer`): it never reached the app; it reached the app and the keyboard sent nothing, or something else; the keyboard sent it and the app did not apply it; the keyboard passed the key on and the app lost it; it was in the box and the keyboard, a key or the app removed it; it landed in another box; or `unknown`.

**The bench is an instrument, not proof.** It is one app. A suspected keyboard bug is still repeated in a real second app (section 8, rule 8).
