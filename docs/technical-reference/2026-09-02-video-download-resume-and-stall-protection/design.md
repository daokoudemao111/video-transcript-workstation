# Video download resume and stall protection design

Date: 2026-09-02
Branch: `codex/deepseek-api-compatibility`

## Observed failure

Task `BV1qsvPzLEdq` reached database progress `0.10` with stage `metadata`, while two packaged yt-dlp processes remained alive with almost no CPU use. The media directory contained only `BV1qsvPzLEdq.mp4.lock`; no target or `.part` file appeared or grew. Pausing and resuming caused the pipeline to write `preflight=0.02` again before returning to 10%.

This proves three separate defects:

1. download execution has no socket, retry, inactivity, or practical absolute deadline;
2. the pipeline does not checkpoint `download` before entering the blocking downloader, so the UI shows the previous metadata stage;
3. resume restarts pipeline control flow and allows progress to move backward, even though yt-dlp supports continuing partial files.

## Required behavior

### Pause and resume

- Pause terminates the active external process tree promptly.
- Existing yt-dlp `.part` and fragment files remain available.
- Resume reuses complete stored metadata and invokes yt-dlp with continuation enabled.
- Resume preserves the highest recorded progress; it must not visually fall from 10% to 2%.
- A lower internal checkpoint reached while replaying prerequisites must not replace the displayed stage/progress.
- When download is entered again, the stage is explicitly `download`.

### Retry

- Explicit Retry is a new attempt rather than Resume.
- Retry resets progress to zero, clears the previous stage and error, and increments retry count.
- Retry may remove stale partial download files only through a deliberate cache operation that targets the current video artifact; it must not delete unrelated media.

### Download network policy

yt-dlp download arguments will include:

- socket timeout: 15 seconds;
- network retries: 3;
- fragment retries: 3;
- continuation and `.part` files enabled;
- newline progress output enabled so activity can be observed.

The subprocess boundary will support an inactivity timeout independent of its existing wall-clock deadline. Any stdout/stderr activity resets the inactivity clock. Download uses:

- 120-second inactivity deadline;
- two-hour absolute deadline as a final safety bound.

A slow but active download may run longer than 120 seconds. A connection that produces no activity for 120 seconds is terminated as a process tree and reported separately from user cancellation or the two-hour absolute deadline.

### Automatic recovery and successful completion

The inactivity deadline is not the final outcome. It triggers a bounded recovery sequence intended to finish the task:

1. terminate the inactive yt-dlp process tree;
2. preserve the current `.part` and fragment files;
3. start a fresh yt-dlp process with the same target and `--continue`;
4. reuse the existing metadata and Cookie snapshot for that task attempt;
5. allow at most two automatic restarts, for three process attempts total.

Each automatic restart remains in the `download` stage and does not move progress back to preflight or metadata. User cancellation or Pause stops immediately and does not consume another automatic attempt. Only after all three attempts fail does the task become `FAILED`.

After yt-dlp exits successfully, the pipeline must verify that the target media file exists and is non-empty, persist its cache completion metadata, extract WAV audio, validate that audio, run the configured ASR engine, and continue to transcript assembly. A successful repair is therefore defined by reaching the normal ASR/transcript path, not merely by replacing an infinite wait with an error.

If the preferred separate video/audio format is unavailable, yt-dlp's existing format expression may fall back to a combined best stream. Format fallback must not silently reduce or omit audio.

### User-facing failure

Download inactivity maps to:

`视频下载长时间无数据，请检查网络、登录状态或 Cookie 后重试`

The message must not expose video URLs, cookies, tokens, command lines, or raw stderr. Existing login, verification, rate-limit, access-denied, and not-found classifications remain intact.

If all automatic attempts are exhausted, the final message includes the attempt count while remaining safe, for example:

`视频下载连续 3 次无数据，请检查网络、登录状态或 Cookie 后重试`

## Progress semantics

- `preflight`: 2%
- `metadata`: 2% while resolving and 10% after completion
- `download`: 10% immediately before the blocking download begins; later detailed progress remains optional for this repair
- `extract_audio`: 42%
- `asr`: 62%
- completion: 100%

Repository progress updates are monotonic within the same attempt. `RESUME` preserves progress. `RETRY` explicitly resets progress and stage before a new attempt.

## Data safety

- Pause never deletes a valid completed artifact.
- Resume never deletes partial files required by yt-dlp continuation.
- Retry cleanup is restricted to the selected task/video cache paths.
- No task, transcript, cookie, configuration, or unrelated media is deleted.

## Testing strategy

Test-driven changes will prove:

- a child process producing periodic output survives beyond the inactivity duration;
- a silent child is terminated after the inactivity deadline;
- an inactive first download attempt automatically restarts and succeeds on a later attempt;
- automatic recovery preserves partial files and never re-enters metadata;
- three inactive attempts produce one safe final failure;
- cancellation remains distinct and prompt;
- yt-dlp receives exact socket/retry/fragment/progress/continuation arguments;
- the pipeline checkpoints `download=0.10` before invoking the downloader;
- pause/resume preserves progress and partial files;
- retry resets progress and clears the old stage/error;
- repeated lower checkpoints during Resume do not regress displayed progress/stage;
- download inactivity produces the exact safe Chinese error;
- existing metadata timeout, successful download, cache reuse, and privacy tests still pass.
- a recovered successful download proceeds through audio extraction and the configured ASR handler.

## Release policy

Build a new local installer only after all backend, frontend, desktop, lint, packaged-content, and privacy checks pass. Keep the branch unmerged until the owner manually verifies pause/resume and stalled-download behavior.
