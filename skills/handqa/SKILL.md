---
name: handqa
description: >-
  Drives a real Android device from an agent for guided human typing or gesture trials, UI tree inspection, screenshots, taps, or single key presses. Applies when checking a phone app or keyboard with a real person, or when a request mentions handqa, handqa-mcp, FIRERPA, a Titan or Elite developer phone, or an Android QA run.
---

# handqa

## Before any run

- Confirm the person asked for the run and is holding the phone. Wait for their explicit start. [README §8, rules 1 and 7](../../README.md#8-use-it-from-an-ai-agent-mcp)
- Tell them what they will see and hear. [README §1](../../README.md#1-what-a-run-looks-and-sounds-like)
- Explain that recording is on by default and offer to turn it off. Their answer covers this run only. [README §8, rule 6](../../README.md#8-use-it-from-an-ai-agent-mcp)
- Never type for the person. [README §8, rule 2](../../README.md#8-use-it-from-an-ai-agent-mcp)

## Connect

Follow [README §3](../../README.md#3-one-time-setup), then run `just qa-connect` from the repository root. Call `device_status` and confirm the device responds before promising any phone work.

## The six MCP tools

- `device_status` checks reachability and FIRERPA version. A failed connection leaves reachability unconfirmed.
- `teleport_and_prep_input` opens an activity and focuses and clears a test field. A wrong field can contain a pre-existing draft, so verify the target before calling.
- `inspect_ui_fast` reads the UI tree and optionally returns a JPEG screenshot. The node list can be truncated.
- `execute_ui_action` performs one tap or key press. A stale selector can act on the wrong screen, so inspect the UI first.
- `request_human_chord_batch` runs guided trials and **blocks** until the person finishes. If the start gate times out, the batch is refused.
- `release_phone` announces that the phone may be used normally. It is refused while a run is driving the phone.

## Running a batch

Group pending checks into about 10 minutes of continuous human work. Ask for the same action at most three times per batch. See [README §8, rules 9 and 11](../../README.md#8-use-it-from-an-ai-agent-mcp).

Set `more_coming=true` only when another batch will follow immediately. If you told the person to wait and the next batch falls through, call `release_phone`. See [README §8, rule 10](../../README.md#8-use-it-from-an-ai-agent-mcp).

Set `human_said_go=true` only when the person just said go in chat for this batch, after settling recording. The card and voice still run first. See [README §8, rules 6 and 7](../../README.md#8-use-it-from-an-ai-agent-mcp).

Never make the person hunt for a screen, setting, or feature: open it directly from the harness (`action`, `data_uri`, `extras`, with `verify_mode: confirm` for non-typing UI steps) whenever supported, and whenever in-app navigation is still needed, give the exact verified menu path and/or exact in-app search query in both the prompt and shade card. See [README §8, rule 12](../../README.md#8-use-it-from-an-ai-agent-mcp).

## Reading results

Use the report's `recording` path to tell the person where the MP4 landed. The default directory is `~/handqa-recordings/`. See [README §4](../../README.md#record-a-run-to-share-on-by-default).

Treat `fault: typo` as the person's typing error. Repeat a failure in a separate app before reporting it as a keyboard problem. See [README §8, rule 8](../../README.md#8-use-it-from-an-ai-agent-mcp).

## Where the truth lives

This skill deliberately leaves the tool table and twelve rules in [README §8](../../README.md#8-use-it-from-an-ai-agent-mcp). Read that section before every run. The full specification is in [docs/firerpa-hitl.md](../../docs/firerpa-hitl.md).

## Registering the MCP server

Generic stdio registration from the repository root. Follow the MCP client's documentation for its configuration file format.

```text
Name: handqa-mcp
Transport: stdio
Command: just qa-mcp
```
