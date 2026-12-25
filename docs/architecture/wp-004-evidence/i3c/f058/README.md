<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# F-058 correction evidence (COORD-20261222-PO-002, first commit)

**Defect.** `identity.recover` read its prompts with a plain blocking read (`sys.stdin.readline()` with echo off, `input()` for the code and the confirmation). Python acts on SIGINT only between bytecodes. If Ctrl-C arrived just before the read started, the read blocked until the next keystroke (DEV-053: 3 of 260 trials under CPU load).

**Correction** in `backend/identity/recover.py`:

- Every prompt now goes through `read_line`. It waits with `select` in slices of at most 0.2 s and reads one byte at a time, only when the terminal has data. A pending SIGINT therefore raises `KeyboardInterrupt` within one slice.
- `read_hidden` keeps the F-052 behaviour unchanged: echo is switched off, the setting is read back, the command refuses before the prompt if echo cannot be disabled, and the settings are restored in `finally`.
- `prompt_line` replaces `input()`.
- A line keeps at most 4096 bytes. The rest of an overlong line is consumed and dropped, so the password policy or the code check refuses it.
- End of input before any data raises `EOFError`, which ends the command as `interrupted`. A partial line at end of input is returned.
- Unchanged: Ctrl-C during the commit is still deferred (`_DeferredInterrupt`), and the outcome lines are as before.

**Deterministic regression:** `backend/identity_tests/test_terminal_interrupt.py`.

- The prompt runs on a pseudo-terminal in a child process. A helper thread exists and the main thread blocks SIGINT, so the kernel delivers the signal to the helper. Python records the signal, but the main thread's system call is not interrupted. This is the lost wake-up state, made certain instead of rare.
- Results with the fix: the hidden and visible prompts end with `KeyboardInterrupt` in under 2 s.
- The control (the previous blocking reader) is still waiting after 3 s. This shows the test reproduces F-058.
- Two pipe tests cover the line bound and end of input.
- Against the previous `recover.py` (`before-fix.txt`): the hidden-prompt case fails because the prompt did not end. The visible-prompt case fails because `prompt_line` did not exist yet, so it shows nothing about timing. The control passes.

**Real Ctrl-C trials** (`ctrl-c-after-fix.txt`). The module is `../ctrl-c/test_ctrl_c_investigation.py` with `AEGIS_CTRL_C_REQUIRE_END=1`. That setting requires each trial to end within 10 s without Enter, with exit 1, `outcome: not changed (interrupted)`, unchanged credentials, exactly one `host-recovery-aborted (interrupted)` event, and no typed secret in the transcript, argv or environment.

| Load | Prompt case | Trials | Hung | Slowest end |
|---|---|---|---|---|
| none | password | 100 | 0 | ≤ 0.11 s overall |
| none | before commit | 100 | 0 | |
| 12 busy processes on 4 CPUs | password | 100 | 0 | ≤ 0.13 s overall |
| 12 busy processes on 4 CPUs | before commit | 100 | 0 | |

There were no individual failures. The existing pty tests are unchanged and have no retries. The full local identity suite passed (349 passed, `identity-tests-local.txt`).

**Limits.** These are local runs in the DEV container (amd64, Python 3.14.6). macOS and Windows terminals do not apply, because the command runs in a Linux container.
