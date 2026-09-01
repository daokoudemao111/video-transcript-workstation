# AI optimization and video preflight stability design

Date: 2026-09-01
Branch: `codex/deepseek-api-compatibility`
Release policy: local-only until the owner approves merge and publication

## Context

Two production failures were observed after installing the first DeepSeek compatibility build:

1. DeepSeek connection testing succeeds, but regenerating an optimized transcript can fail with `文稿优化服务返回了无效结果`.
2. Bilibili tasks remain in `PROCESSING`, stage `preflight`, progress `0.02`, while their `yt-dlp` metadata processes never exit.

The optimized transcript is one atomic product consisting of a content summary, chapters, and a readable article. A partial result must never replace an existing complete result.

## Goals

- Process every ASR segment exactly once without truncating or discarding source content.
- Save an optimized transcript only when summary, chapters, and article are all valid.
- Report the exact optimization phase and safe failure category without exposing credentials or provider output.
- Improve the probability that video metadata resolution succeeds under temporary network problems.
- Guarantee that an external process cannot leave a task permanently at 2%.
- Recover tasks left in `PROCESSING` after an application or machine restart.

## Non-goals

- Do not publish or push the changes to GitHub.
- Do not silently omit failed ASR chunks.
- Do not save partial optimization output.
- Do not retry indefinitely or automatically spend an unbounded amount of API credit.
- Do not guarantee success when the platform is unavailable, requires verification, or denies access.

## AI optimization design

### Complete chunking

The service will continue to split on ASR segment boundaries, but use a smaller per-chunk character budget selected by tests and provider constraints. Chunking is partitioning, not truncation:

- every input segment belongs to exactly one chunk;
- segment order and text are preserved;
- the first and last segments are retained;
- no source character is deliberately removed;
- absolute millisecond timestamps remain unchanged.

Each chunk produces a local summary, local chapters, and a readable article. All chunk results are held as temporary in-memory values until the entire operation succeeds.

### Provider response handling

For Chat Completions responses, the client will inspect and classify:

- HTTP status and safe provider error metadata;
- `finish_reason`, including length truncation and content filtering;
- missing, empty, or unsupported `message.content`;
- compatible textual content representations where the provider returns a structured content collection;
- JSON code fences and surrounding explanatory text already tolerated by the parser.

The client must not use `reasoning_content` as the optimized transcript. It may detect its presence only to explain that no final answer was returned. API keys, authorization headers, complete prompts, complete transcripts, and raw model output must not be logged or included in user-facing errors.

Malformed output receives one format-repair request. The repair request has the same timeout and validation rules. If it fails, the error identifies whether the failure occurred in a numbered chunk or in final summary generation.

### Atomic assembly and save

After all chunks pass validation:

1. concatenate readable articles in source order;
2. concatenate chapters in absolute timestamp order and validate ranges/non-overlap;
3. generate one global summary from all chunk summaries when multiple chunks exist;
4. validate the final summary, chapters, and article together;
5. save once in a database transaction.

Any failure before step 5 leaves the previously saved optimized transcript unchanged. The API returns a safe, actionable error such as `第 2/4 块输出超过长度限制并被截断` or `全局内容总结没有返回有效结果`.

## Video preflight design

### Reduce unnecessary metadata calls

When an imported video record already contains trusted title, author, cover, platform video ID, and normalized URL, the pipeline should reuse those fields instead of repeating metadata resolution solely to populate the same fields. Media resolution needed for the actual download remains separate and must still be performed when required.

### Bounded external execution

`ProcessRunner` will support an explicit wall-clock timeout. Metadata resolution will use:

- a 90-second total process deadline;
- bounded yt-dlp socket timeout;
- at most two network/extractor retries;
- cancellation checks throughout the wait;
- process-tree termination on cancellation or timeout.

Download and media extraction can receive stage-appropriate deadlines separately; the initial change must at minimum protect metadata resolution, the reproduced failure boundary.

Timeout raises a dedicated exception rather than masquerading as cancellation or a generic exit-code error. Platform mapping converts it to a user-safe message such as `获取视频信息超时，请检查网络、登录状态或 Cookie 后重试`.

### Error classification

Safe stderr classification will distinguish the existing categories plus timeout:

- login or stale cookies;
- verification/captcha;
- rate limiting;
- access denied/private video;
- not found/unavailable;
- network or metadata timeout;
- generic platform response failure.

Sensitive URLs, cookies, tokens, and headers remain redacted.

### Startup recovery

An in-process executor cannot resume work from a previous application process. On desktop startup, tasks still marked `PROCESSING` are transitioned to `FAILED` with `上次处理被异常中断，请重试`. This happens before waiting tasks are scheduled. No stale task is automatically retried because doing so may repeat downloads, platform requests, or paid API work without explicit user intent.

## User experience

- Progress no longer remains indefinitely at 2%.
- A timed-out metadata process becomes a failed task with a visible Retry action.
- Restarting the application converts orphaned processing tasks into actionable failures.
- Optimization failures identify the chunk/final-summary phase and category.
- Existing optimized output remains visible after a failed regeneration attempt.

## Testing strategy

Implementation follows test-driven development.

AI tests will prove:

- chunk partitioning preserves every ASR segment exactly once and in order;
- structured and compatible chat content is parsed;
- `finish_reason=length`, content filtering, empty content, and repair failure produce specific safe errors;
- credentials and raw model output never appear in errors;
- failure of any chunk or the global summary does not overwrite the previous result;
- all three final sections must validate before a save.

Process and pipeline tests will prove:

- a hanging subprocess is terminated at its deadline;
- cancellation still wins promptly;
- timeout errors are classified separately and sanitized;
- yt-dlp receives bounded socket/retry arguments;
- existing imported metadata is reused only when complete enough;
- orphaned `PROCESSING` tasks become failed on startup;
- normal successful tasks and existing retry behavior remain unchanged.

Full backend, Ruff, frontend, desktop, packaged-content, and privacy checks must pass before a new local installer is offered for manual testing.

## Operational notes

The currently observed stuck yt-dlp processes and database rows are evidence from the installed build, not part of the repository state. The new installer must be tested with fresh retries after the owner closes or cancels the old running tasks. No existing user task, media, transcript, cookie, or API configuration will be deleted by the implementation.
