# Subtitle-ASR Fusion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a deterministic, conservative fusion core that aligns saved platform subtitles with complete-audio ASR segments, preserves one-sided content, records unresolved candidate text, and atomically persists the fused transcript.

**Architecture:** Add an isolated `app.fusion` package with immutable contracts, text normalization, monotonic dynamic-programming alignment, conservative fusion rules, a transactional repository, and a small orchestration service. The core consumes normalized database-independent segment values; platform adapters and ASR engines remain unaware of fusion.

**Tech Stack:** Python 3.11 standard library (`dataclasses`, `difflib`, `enum`, `html`, `re`), SQLAlchemy 2, SQLite, pytest, Ruff.

## Global Constraints

- Platform subtitle and ASR source rows must never be overwritten by fusion.
- ASR input is mandatory; an empty ASR list must fail instead of producing a subtitle-only transcript.
- Empty platform subtitles are allowed and must produce a complete ASR-based fused transcript.
- Uncertain conflicts retain both candidates and leave `selected_text` empty with `ConflictStatus.PENDING`.
- No LLM, server API, media download, Whisper, CUDA, Ollama, model, Docker, WSL, or new dependency is used.
- A fusion score is decision evidence only, not a calibrated statistical probability.
- Re-running fusion replaces prior fused segments and conflicts in one transaction; failure preserves the prior complete result.
- Platform adapters must not import `app.fusion`.
- Every production behavior is observed failing in an automated test before implementation.

---

### Task 1: Fusion Contracts and Input Normalization

**Files:**
- Create: `backend/app/fusion/__init__.py`
- Create: `backend/app/fusion/errors.py`
- Create: `backend/app/fusion/types.py`
- Create: `backend/app/fusion/normalization.py`
- Create: `backend/tests/fusion/test_normalization.py`

**Interfaces:**
- Produces `SegmentSource`, `FusedSource`, `ConflictReason`, `FusionSegmentInput`, `PreparedSegment`, `AlignedPair`, `FusedSegmentData`, `ConflictData`, `FusionResult`, `FusionConfig`, `normalize_segments()`, and `prepare_segment()`.
- Later tasks import only these public contracts from `app.fusion`.

- [ ] **Step 1: Write failing contract and normalization tests**

Create tests equivalent to:

```python
def test_matching_normalization_preserves_original_text_and_extracts_semantics() -> None:
    source = FusionSegmentInput(
        start_ms=0,
        end_ms=1200,
        text="<b>今天不买 12 个。</b>",
        source=SegmentSource.PLATFORM,
        confidence=None,
    )

    prepared = prepare_segment(source)

    assert prepared.original is source
    assert prepared.matching_text == "今天不买12个"
    assert prepared.numbers == ("12",)
    assert prepared.negations == ("不",)


def test_segments_are_validated_sorted_and_source_checked() -> None:
    later = FusionSegmentInput(1000, 1800, " 后一句 ", SegmentSource.ASR, 0.8)
    earlier = FusionSegmentInput(0, 800, "前一句", SegmentSource.ASR, 0.9)

    normalized = normalize_segments([later, earlier], SegmentSource.ASR)

    assert [item.text for item in normalized] == ["前一句", "后一句"]


@pytest.mark.parametrize(
    "segment",
    [
        FusionSegmentInput(-1, 10, "文本", SegmentSource.ASR, 0.8),
        FusionSegmentInput(10, 10, "文本", SegmentSource.ASR, 0.8),
        FusionSegmentInput(0, 10, "   ", SegmentSource.ASR, 0.8),
        FusionSegmentInput(0, 10, "文本", SegmentSource.ASR, 1.1),
        FusionSegmentInput(0, 10, "文本", SegmentSource.PLATFORM, 0.8),
    ],
)
def test_invalid_or_wrong_source_segments_are_rejected(segment) -> None:
    with pytest.raises(FusionInputError):
        normalize_segments([segment], SegmentSource.ASR)
```

Also test HTML entity decoding, punctuation/whitespace removal only in `matching_text`, lowercase Latin comparison, and stable ordering for equal timestamps.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/fusion/test_normalization.py
```

Expected: collection fails with `ModuleNotFoundError: No module named 'app.fusion'`.

- [ ] **Step 3: Implement contracts and validation**

Use these public shapes:

```python
class SegmentSource(str, Enum):
    PLATFORM = "platform"
    ASR = "asr"


class FusedSource(str, Enum):
    MATCHED = "matched"
    ASR_SUPPLEMENT = "asr_supplement"
    PLATFORM_SUPPLEMENT = "platform_supplement"
    CONFLICT = "conflict"


class ConflictReason(str, Enum):
    TEXT_MISMATCH = "text_mismatch"
    NUMBER_MISMATCH = "number_mismatch"
    NEGATION_MISMATCH = "negation_mismatch"
    TIME_DRIFT = "time_drift"
    PLATFORM_ONLY = "platform_only"
    LOW_CONFIDENCE_ASR_ONLY = "low_confidence_asr_only"


@dataclass(frozen=True, slots=True)
class FusionSegmentInput:
    start_ms: int
    end_ms: int
    text: str
    source: SegmentSource
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class PreparedSegment:
    original: FusionSegmentInput
    matching_text: str
    numbers: tuple[str, ...]
    negations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AlignedPair:
    platform: PreparedSegment | None
    asr: PreparedSegment | None
    score: float
    time_iou: float
    text_similarity: float


@dataclass(frozen=True, slots=True)
class FusedSegmentData:
    start_ms: int
    end_ms: int
    text: str
    source: FusedSource
    confidence: float
    has_conflict: bool


@dataclass(frozen=True, slots=True)
class ConflictData:
    start_ms: int
    end_ms: int
    platform_text: str | None
    asr_text: str | None
    reason: ConflictReason


@dataclass(frozen=True, slots=True)
class FusionResult:
    segments: tuple[FusedSegmentData, ...]
    conflicts: tuple[ConflictData, ...]
    fused_text: str
    algorithm_info: Mapping[str, str | int | float | bool | None]


@dataclass(frozen=True, slots=True)
class FusionConfig:
    min_candidate_score: float = 0.34
    agreement_similarity: float = 0.78
    duplicate_similarity: float = 0.92
    max_time_drift_ms: int = 1800
    low_asr_confidence: float = 0.55
```

`normalize_segments()` trims output text, validates time/confidence/source, uses the input index as the stable sort tie-breaker, and returns a tuple. `prepare_segment()` uses `html.unescape`, removes tags, lowers Latin text, removes punctuation and spaces only from matching text, and extracts ordered numbers and the longest matching negation tokens without mutating original text.

- [ ] **Step 4: Verify GREEN and lint**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/fusion/test_normalization.py
.venv\Scripts\python.exe -m ruff check --no-cache backend/app/fusion backend/tests/fusion
```

Expected: normalization tests pass and Ruff reports `All checks passed!`.

- [ ] **Step 5: Commit Task 1**

```powershell
git add backend/app/fusion backend/tests/fusion/test_normalization.py
git commit -m "feat: define fusion contracts and normalization"
```

---

### Task 2: Monotonic Alignment and Same-Source Deduplication

**Files:**
- Create: `backend/app/fusion/alignment.py`
- Create: `backend/tests/fusion/test_alignment.py`
- Modify: `backend/app/fusion/__init__.py`

**Interfaces:**
- Consumes normalized `FusionSegmentInput` and `FusionConfig` from Task 1.
- Produces `deduplicate_segments(segments, config) -> tuple[FusionSegmentInput, ...]`, `score_pair(platform, asr, config) -> AlignedPair`, and `align_segments(platform, asr, config) -> tuple[AlignedPair, ...]`.

- [ ] **Step 1: Write failing alignment tests**

Cover these concrete behaviors:

```python
def test_alignment_is_monotonic_under_fixed_subtitle_drift() -> None:
    platform = platform_segments((900, 1700, "第一句"), (1900, 2700, "第二句"))
    asr = asr_segments((0, 800, "第一句"), (1000, 1800, "第二句"))

    aligned = align_segments(platform, asr, FusionConfig())

    assert [(pair.platform.original.text, pair.asr.original.text) for pair in aligned] == [
        ("第一句", "第一句"),
        ("第二句", "第二句"),
    ]


def test_alignment_never_reuses_one_segment() -> None:
    platform = platform_segments((0, 600, "开始"), (600, 1200, "开始"))
    asr = asr_segments((0, 1200, "开始"))

    aligned = align_segments(platform, asr, FusionConfig())

    assert sum(pair.asr is not None for pair in aligned) == 1
    assert len(aligned) == 2


def test_adjacent_same_source_echo_is_removed_but_distinct_text_is_kept() -> None:
    asr = asr_segments(
        (0, 800, "欢迎来到频道"),
        (400, 1000, "欢迎来到频道"),
        (1100, 1800, "今天讲测试"),
    )

    deduplicated = deduplicate_segments(asr, FusionConfig())

    assert [item.text for item in deduplicated] == ["欢迎来到频道", "今天讲测试"]
```

Also assert unmatched segments remain in time order, numeric/negation mismatches reduce candidate score, no time overlap plus unrelated text does not force a pair, and equal-score paths are deterministic.

- [ ] **Step 2: Run tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/fusion/test_alignment.py
```

Expected: import fails because `app.fusion.alignment` does not exist.

- [ ] **Step 3: Implement scoring and dynamic programming**

Implement helpers with these formulas:

```python
time_iou = overlap_ms / union_ms if overlap_ms else 0.0
distance_score = max(0.0, 1.0 - endpoint_distance_ms / config.max_time_drift_ms)
text_similarity = SequenceMatcher(None, platform.matching_text, asr.matching_text).ratio()
semantic_penalty = 0.35 if numbers_differ else 0.0
semantic_penalty += 0.35 if negations_differ else 0.0
score = clamp(0.45 * text_similarity + 0.35 * time_iou + 0.20 * distance_score - semantic_penalty)
```

The DP matrix at `(i, j)` chooses exactly one deterministic action:

```python
pair: dp[i - 1][j - 1] + candidate.score  # only at/above min_candidate_score
platform_only: dp[i - 1][j] - 0.18
asr_only: dp[i][j - 1] - 0.12
```

Use tie priority `pair`, `asr_only`, `platform_only`. Backtracking returns ascending order and never duplicates an input. `deduplicate_segments()` removes only adjacent same-source segments with overlapping time and similarity at/above `duplicate_similarity`; when duplicates differ in confidence, keep the higher-confidence original.

- [ ] **Step 4: Verify alignment tests and existing normalization tests**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/fusion/test_normalization.py backend/tests/fusion/test_alignment.py
.venv\Scripts\python.exe -m ruff check --no-cache backend/app/fusion backend/tests/fusion
```

- [ ] **Step 5: Commit Task 2**

```powershell
git add backend/app/fusion backend/tests/fusion/test_alignment.py
git commit -m "feat: align subtitle and ASR timelines"
```

---

### Task 3: Conservative Fusion Rules and Conflict Output

**Files:**
- Create: `backend/app/fusion/engine.py`
- Create: `backend/tests/fusion/test_engine.py`
- Modify: `backend/app/fusion/__init__.py`

**Interfaces:**
- Consumes Task 2 `align_segments()` output.
- Produces `FusionEngine(config=FusionConfig())` and `FusionEngine.fuse(platform_segments, asr_segments) -> FusionResult`.

- [ ] **Step 1: Write failing fusion-rule tests**

Add separate tests for agreement, additions, and conflicts:

```python
def test_asr_only_sentence_is_kept_as_supplement() -> None:
    result = FusionEngine().fuse(
        platform_segments((0, 800, "第一句。")),
        asr_segments((0, 800, "第一句"), (900, 1600, "遗漏补充", 0.9)),
    )
    assert [item.source for item in result.segments] == [
        FusedSource.MATCHED,
        FusedSource.ASR_SUPPLEMENT,
    ]
    assert result.conflicts == ()
    assert "遗漏补充" in result.fused_text


def test_uncertain_text_conflict_keeps_both_candidates() -> None:
    result = FusionEngine().fuse(
        platform_segments((0, 1000, "今天去北京")),
        asr_segments((0, 1000, "明天去上海", 0.92)),
    )
    assert result.conflicts[0].reason is ConflictReason.TEXT_MISMATCH
    assert result.conflicts[0].platform_text == "今天去北京"
    assert result.conflicts[0].asr_text == "明天去上海"
    assert result.segments[0].text == (
        "[可能存在识别冲突]\n"
        "平台字幕：今天去北京\n"
        "语音识别：明天去上海"
    )
    assert result.segments[0].has_conflict is True


@pytest.mark.parametrize(
    ("platform_text", "asr_text", "reason"),
    [
        ("需要 12 个", "需要 20 个", ConflictReason.NUMBER_MISMATCH),
        ("今天可以提交", "今天不可以提交", ConflictReason.NEGATION_MISMATCH),
    ],
)
def test_key_semantic_differences_always_create_conflict(
    platform_text, asr_text, reason
) -> None:
    result = FusionEngine().fuse(
        platform_segments((0, 1000, platform_text)),
        asr_segments((0, 1000, asr_text, 0.95)),
    )
    assert result.conflicts[0].reason is reason
```

Also test: platform-only creates `PLATFORM_ONLY`; low-confidence ASR-only creates `LOW_CONFIDENCE_ASR_ONLY`; platform-empty returns all ASR; ASR-empty raises `FusionInputError("缺少完整音频识别结果")`; clear punctuation may come from agreeing platform text; excessive drift creates `TIME_DRIFT`; output ordering and `fused_text` are deterministic.

- [ ] **Step 2: Run tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/fusion/test_engine.py
```

Expected: import fails because `app.fusion.engine` does not exist.

- [ ] **Step 3: Implement conservative decisions**

`FusionEngine.fuse()` must:

```python
platform = deduplicate_segments(
    normalize_segments(platform_segments, SegmentSource.PLATFORM), self.config
)
asr = deduplicate_segments(
    normalize_segments(asr_segments, SegmentSource.ASR), self.config
)
if not asr:
    raise FusionInputError("缺少完整音频识别结果")
aligned = align_segments(platform, asr, self.config)
```

For each pair, decide in this exact priority:

1. Number mismatch.
2. Negation mismatch.
3. Platform-only.
4. ASR-only below `low_asr_confidence`.
5. ASR-only at adequate confidence.
6. Matching text at/above `agreement_similarity` and drift within tolerance.
7. Matching text with drift beyond tolerance.
8. Remaining paired text mismatch.

Conflict output uses the fixed three-line display format. Non-conflict agreement keeps platform punctuation only when both normalized texts are equal; otherwise keep ASR original text. Segment bounds span available candidates. Clamp evidence scores to `[0.0, 1.0]`. Build `fused_text` only by newline-joining output segment text. Include `algorithm="ordered-dp-conservative"`, `version=1`, and all `FusionConfig` values in `algorithm_info`.

- [ ] **Step 4: Verify all pure fusion tests and platform isolation**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/fusion
.venv\Scripts\python.exe -m ruff check --no-cache backend/app/fusion backend/tests/fusion
rg -n "app\.fusion" backend/app/platforms
```

Expected: fusion tests pass, Ruff passes, and the platform search returns no matches.

- [ ] **Step 5: Commit Task 3**

```powershell
git add backend/app/fusion backend/tests/fusion/test_engine.py
git commit -m "feat: fuse transcripts conservatively"
```

---

### Task 4: Transactional Fusion Repository

**Files:**
- Create: `backend/app/fusion/repository.py`
- Create: `backend/tests/fusion/test_repository.py`
- Modify: `backend/app/fusion/errors.py`
- Modify: `backend/app/fusion/__init__.py`

**Interfaces:**
- Produces `FusionInput(platform_segments, asr_segments)`, `FusionRepository.load_input(video_id) -> FusionInput`, and `FusionRepository.replace_result(video_id, result) -> Transcript`.
- Uses existing `SubtitleSource`, `SubtitleSegment`, `ASRSegment`, `Transcript`, `TranscriptSegment`, and `TranscriptConflict` tables without a migration.

- [ ] **Step 1: Write failing repository tests**

Create a SQLite-backed repository fixture and tests proving:

```python
def test_load_input_uses_latest_subtitle_source_and_all_asr_segments(...) -> None:
    # Add two subtitle sources for one video and ASR rows out of order.
    loaded = repository.load_input(video_id)
    assert [item.text for item in loaded.platform_segments] == ["最新字幕"]
    assert [item.text for item in loaded.asr_segments] == ["第一段", "第二段"]


def test_replace_result_replaces_segments_conflicts_and_preserves_sources(...) -> None:
    first = repository.replace_result(video_id, fusion_result("旧融合", conflict=True))
    saved = repository.replace_result(video_id, fusion_result("新融合", conflict=False))
    assert saved.id == first.id
    assert saved.fused_text == "新融合"
    assert persisted_segment_texts(factory, saved.id) == ["新融合"]
    assert persisted_conflicts(factory, saved.id) == []
    assert source_subtitle_and_asr_rows_are_unchanged(factory, video_id)
```

Add tests for missing video, absent ASR input, creating a transcript when none exists, mapping each enum to stored string/status, merging fusion algorithm info into existing JSON model information, and a SQLite trigger that rejects one new segment to prove the previous fused text/segments/conflicts remain unchanged after rollback.

- [ ] **Step 2: Run tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/fusion/test_repository.py
```

Expected: import fails because `app.fusion.repository` does not exist.

- [ ] **Step 3: Implement transactional reads and replacement**

Use:

```python
@dataclass(frozen=True, slots=True)
class FusionInput:
    platform_segments: tuple[FusionSegmentInput, ...]
    asr_segments: tuple[FusionSegmentInput, ...]


class FusionRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None: ...
    def load_input(self, video_id: int) -> FusionInput: ...
    def replace_result(self, video_id: int, result: FusionResult) -> Transcript: ...
```

`load_input()` selects the newest `SubtitleSource` by descending ID, then orders source segments and ASR segments by `(start_ms, end_ms, id)`. No subtitle source returns an empty platform tuple. No video or no ASR rows raises `FusionPersistenceError` with a Chinese actionable message.

`replace_result()` opens one `session_factory.begin()` transaction, selects the latest transcript by descending ID, creates it if missing, then deletes that transcript's old `TranscriptSegment` and `TranscriptConflict` rows. Insert every new row, store conflict status as `ConflictStatus.PENDING`, leave `selected_text=None`, update `fused_text`, and merge `{"fusion": result.algorithm_info}` into existing JSON-object `model_info`. Convert `SQLAlchemyError` to `FusionPersistenceError("保存融合稿失败，旧结果已保留") from None`.

- [ ] **Step 4: Verify repository, ASR repository, and model tests**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/fusion/test_repository.py backend/tests/asr/test_asr_repository.py backend/tests/db/test_models.py
.venv\Scripts\python.exe -m ruff check --no-cache backend/app/fusion backend/tests/fusion
```

- [ ] **Step 5: Commit Task 4**

```powershell
git add backend/app/fusion backend/tests/fusion/test_repository.py
git commit -m "feat: persist fused transcripts atomically"
```

---

### Task 5: Fusion Service, Documentation, and Full Regression

**Files:**
- Create: `backend/app/fusion/service.py`
- Create: `backend/tests/fusion/test_service.py`
- Modify: `backend/app/fusion/__init__.py`
- Modify: `backend/tests/platforms/test_registry.py`
- Modify: `README.md`
- Modify: `tests/runtime/Documentation.Tests.ps1`

**Interfaces:**
- Produces `FusionService(engine, repository)` and `FusionService.run(video_id, cancel_requested=None) -> FusionResult`.
- Keeps integration with `LocalTaskExecutor`, FastAPI transcript endpoints, frontend conflict handling, and real ASR for later roadmap batches.

- [ ] **Step 1: Write failing service and documentation tests**

Use recording fakes to verify checkpoints:

```python
def test_service_loads_fuses_and_persists_in_order() -> None:
    repository = RecordingRepository(valid_input())
    engine = RecordingFusionEngine(valid_result())

    result = FusionService(engine, repository).run(video_id=7)

    assert repository.events == ["load:7", "save:7"]
    assert engine.inputs == [repository.loaded]
    assert repository.saved == [(7, result)]


@pytest.mark.parametrize("cancel_at", [1, 2, 3])
def test_cancellation_never_persists_partial_result(cancel_at: int) -> None:
    # Return true on the selected checkpoint: after load, before fusion, or before save.
    with pytest.raises(FusionCancelledError):
        service.run(7, cancel_requested=checkpoint_cancel(cancel_at))
    assert repository.saved == []
```

Add tests that engine and repository failures propagate without a second save, and update the platform architecture test so `app.fusion` remains forbidden. Add a runtime documentation assertion requiring README phrases `字幕-ASR 融合核心已验证` and `真实视频内容融合尚未验证`.

- [ ] **Step 2: Run tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/fusion/test_service.py backend/tests/platforms/test_registry.py
pwsh -NoProfile -File scripts/test-runtime.ps1
```

Expected: service import fails and the new README assertion fails.

- [ ] **Step 3: Implement service checkpoints and honest documentation**

Use:

```python
class FusionService:
    def __init__(self, engine: FusionEngine, repository: FusionRepository) -> None: ...

    def run(
        self,
        video_id: int,
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> FusionResult:
        self._check_cancelled(cancel_requested)
        source = self._repository.load_input(video_id)
        self._check_cancelled(cancel_requested)
        result = self._engine.fuse(source.platform_segments, source.asr_segments)
        self._check_cancelled(cancel_requested)
        self._repository.replace_result(video_id, result)
        return result
```

`_check_cancelled()` raises `FusionCancelledError("字幕与语音识别融合已取消")`. Update README's verified scope and remaining limitations: pure rules, fake/sample data, atomic persistence, and conflict traceability are verified; real model output, real platform subtitle quality, API/UI conflict resolution, and full task orchestration remain unverified. Remove stale statements that all subtitle fusion is unimplemented, but do not claim the complete processing flow works.

- [ ] **Step 4: Run focused fusion and architecture checks**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/fusion backend/tests/platforms/test_registry.py
.venv\Scripts\python.exe -m ruff check --no-cache backend/app/fusion backend/tests/fusion backend/tests/platforms/test_registry.py
rg -n "app\.fusion" backend/app/platforms
```

Expected: tests and Ruff pass; platform search has no matches.

- [ ] **Step 5: Run full project verification**

```powershell
pwsh -NoProfile -File scripts/test.ps1
git diff --check
git status --short
```

Expected: runtime tests, all backend tests, Ruff, 26 frontend tests, and Vite build pass; only planned files are modified.

- [ ] **Step 6: Request read-only review and fix blocking findings test-first**

Review `main..HEAD` for correctness, conflict conservatism, transactional rollback, platform isolation, and missing tests. Every Critical or Important finding must receive a failing regression test before its implementation fix, followed by `scripts/test.ps1`.

- [ ] **Step 7: Commit Task 5**

```powershell
git add backend/app/fusion backend/tests/fusion backend/tests/platforms/test_registry.py README.md tests/runtime/Documentation.Tests.ps1
git commit -m "test: verify subtitle ASR fusion core"
```

- [ ] **Step 8: Merge and verify on main**

Fast-forward the reviewed branch to `main`, run `pwsh -NoProfile -File scripts/test.ps1` in the main project directory, restart local services only if application code used by them changed, then clean the project-local worktree and merged branch. Do not install optional inference or browser components.

## Self-Review Record

- Spec coverage: input validation, original preservation, ordered alignment, drift, duplicates, one-sided content, text/number/negation conflicts, low-confidence evidence, fixed display text, atomic replacement, cancellation, isolation, and honest verification boundaries are assigned to explicit tasks.
- Placeholder scan: no undefined later decision, generic error-handling instruction, or deferred production function remains.
- Type consistency: Tasks 2-5 consume the exact enums, dataclasses, engine, repository, and service signatures introduced earlier.
- Scope: API endpoints, frontend conflict resolution, refinement, export, real model inference, and task-pipeline wiring remain outside batch 07 as required.
