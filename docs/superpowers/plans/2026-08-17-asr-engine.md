# ASR Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build testable local and OpenAI-compatible ASR engines that always consume the complete managed audio file, require explicit server-upload approval, and atomically persist normalized segments and full ASR text.

**Architecture:** Add a focused `app.asr` package whose public protocol is independent of `faster-whisper` and HTTP details. `LocalASREngine` wraps an injectable backend under the existing GPU lock, `OpenAICompatibleASREngine` wraps HTTPX behind a one-time upload gate, and `ASRService` owns selection, fallback, checkpoints, and persistence.

**Tech Stack:** Python 3.11, dataclasses, SQLAlchemy 2, SQLite, HTTPX MockTransport, pytest, Ruff.

## Global Constraints

- Do not install `faster-whisper`, CTranslate2/CUDA Python packages, or Whisper models in this plan.
- Do not access a real ASR server or upload real audio; remote tests must use `httpx.MockTransport`.
- Audio inputs must resolve beneath the project `.runtime` and must be ordinary local files.
- The ASR API accepts no subtitle argument and exposes no skip-ASR switch.
- Local mode defaults to `large-v3`, `cuda`, and `int8_float16`; this is configuration only until real CUDA inference is separately approved and verified.
- API fallback defaults to disabled, and enabling fallback never bypasses one-time upload approval.
- API keys, Authorization headers, cookies, and audio contents must not appear in logs or exception messages.
- Platform adapters must not import ASR, fusion, or refinement modules.
- Every production behavior is implemented test-first and committed only after its focused tests and Ruff checks pass.

---

## File Structure

- Create `backend/app/asr/__init__.py`: stable public exports only.
- Create `backend/app/asr/types.py`: immutable request, segment, result, local profile, and remote config objects.
- Create `backend/app/asr/errors.py`: typed ASR configuration, result, upload, local, and remote errors.
- Create `backend/app/asr/validation.py`: managed audio and segment normalization.
- Create `backend/app/asr/base.py`: engine and local backend protocols.
- Create `backend/app/asr/local.py`: local profile resolution and GPU-locked backend adapter.
- Create `backend/app/asr/approval.py`: one-time upload approval gate.
- Create `backend/app/asr/remote.py`: OpenAI-compatible multipart ASR client.
- Create `backend/app/asr/repository.py`: transactional segment and transcript persistence.
- Create `backend/app/asr/service.py`: checkpoints, engine selection, fallback, and persistence.
- Create `backend/tests/asr/`: focused tests and test helpers for each module.
- Modify `README.md`: document verified offline ASR scope and remaining large-download/CUDA gate.

---

### Task 1: ASR Contracts and Validation

**Files:**
- Create: `backend/app/asr/__init__.py`
- Create: `backend/app/asr/types.py`
- Create: `backend/app/asr/errors.py`
- Create: `backend/app/asr/base.py`
- Create: `backend/app/asr/validation.py`
- Create: `backend/tests/asr/test_validation.py`

**Interfaces:**
- Produces: `ASRRequest`, `ASRSegmentData`, `ASRResult`, `LocalASRConfig`, `OpenAIASRConfig`, `ASREngine`, `LocalASRBackend`, `validate_audio_path()`, and `normalize_segments()`.
- Consumes: `EngineMode` from `app.db.types` and `ensure_inside_runtime()` from `app.core.paths`.

- [ ] **Step 1: Write failing validation tests**

```python
def test_audio_request_requires_existing_file_inside_runtime(tmp_path: Path) -> None:
    runtime = tmp_path / ".runtime"
    audio = runtime / "media" / "audio" / "bilibili" / "BV1.wav"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"audio")
    request = ASRRequest(task_id=7, video_id=3, audio_path=audio, language_hint="zh")
    assert validate_audio_path(runtime, request.audio_path) == audio.resolve()
    with pytest.raises(ASRInputError, match="outside managed runtime root"):
        validate_audio_path(runtime, tmp_path / "outside.wav")


def test_segments_are_sorted_trimmed_and_build_one_full_text() -> None:
    result = build_result(
        segments=[
            ASRSegmentData(start_ms=900, end_ms=1300, text=" 第二句 ", confidence=0.8),
            ASRSegmentData(start_ms=0, end_ms=800, text="第一句", confidence=0.9),
        ],
        language="zh",
        model_name="offline-test",
        mode=EngineMode.LOCAL,
        model_info={"device": "test"},
    )
    assert [segment.text for segment in result.segments] == ["第一句", "第二句"]
    assert result.full_text == "第一句\n第二句"


@pytest.mark.parametrize(
    "segment",
    [
        ASRSegmentData(-1, 10, "text", 0.5),
        ASRSegmentData(10, 10, "text", 0.5),
        ASRSegmentData(0, 10, "   ", 0.5),
        ASRSegmentData(0, 10, "text", 1.1),
    ],
)
def test_invalid_segments_are_rejected(segment: ASRSegmentData) -> None:
    with pytest.raises(ASRResultError):
        normalize_segments([segment])
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr/test_validation.py
```

Expected: collection fails with `ModuleNotFoundError: No module named 'app.asr'`.

- [ ] **Step 3: Implement immutable contracts and validation**

Use these exact signatures:

```python
@dataclass(frozen=True, slots=True)
class ASRRequest:
    task_id: int
    video_id: int
    audio_path: Path
    language_hint: str | None = None


@dataclass(frozen=True, slots=True)
class ASRSegmentData:
    start_ms: int
    end_ms: int
    text: str
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class ASRResult:
    segments: tuple[ASRSegmentData, ...]
    full_text: str
    language: str | None
    model_name: str
    mode: EngineMode
    model_info: Mapping[str, JSONScalar]


JSONScalar = str | int | float | bool | None


@dataclass(frozen=True, slots=True)
class LocalASRConfig:
    model_name: str = "large-v3"
    device: str = "cuda"
    compute_type: str = "int8_float16"
    batch_size: int = 8


@dataclass(frozen=True, slots=True)
class OpenAIASRConfig:
    base_url: str
    model_name: str
    api_key: SecretStr = field(repr=False)
    timeout_seconds: float = 120.0
    max_retries: int = 2


class ASREngine(Protocol):
    mode: EngineMode

    def transcribe(
        self,
        request: ASRRequest,
        *,
        cancel_requested: Callable[[], bool] | None = None,
        upload_approval_id: str | None = None,
    ) -> ASRResult: ...
```

`validate_audio_path(runtime_root, audio_path)` must call `ensure_inside_runtime`, require `.wav`, and require `is_file()`. `normalize_segments()` must trim text, validate timestamps/confidence, sort by `(start_ms, end_ms)`, reject an empty result, and return a tuple. `build_result()` must derive `full_text` only from normalized segments.

- [ ] **Step 4: Run focused tests and Ruff**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr/test_validation.py
.venv\Scripts\ruff.exe check --no-cache backend/app/asr backend/tests/asr
```

Expected: all validation tests pass and Ruff reports `All checks passed!`.

- [ ] **Step 5: Commit Task 1**

```powershell
git add backend/app/asr backend/tests/asr/test_validation.py
git commit -m "feat: define ASR contracts and validation"
```

---

### Task 2: Local Engine Profiles and GPU Lock

**Files:**
- Create: `backend/app/asr/local.py`
- Create: `backend/tests/asr/test_local.py`
- Modify: `backend/app/asr/__init__.py`

**Interfaces:**
- Consumes: Task 1 contracts plus `GpuExclusiveLock.acquire(timeout=...)`.
- Produces: `LocalASREngine`, `LocalBackendResult`, and `resolve_local_config(low_memory_level)`.

- [ ] **Step 1: Write failing local engine tests**

```python
def test_default_and_low_memory_profiles_are_explicit() -> None:
    assert resolve_local_config("off") == LocalASRConfig(
        model_name="large-v3", device="cuda", compute_type="int8_float16", batch_size=8
    )
    assert resolve_local_config("medium").model_name == "medium"
    assert resolve_local_config("small").model_name == "small"


def test_local_engine_passes_the_complete_audio_path_under_gpu_lock(audio_request) -> None:
    observed: list[tuple[Path, bool]] = []
    lock_state = TrackingGpuLock()
    backend = RecordingBackend(
        lambda path, config, language: observed.append((path, lock_state.held))
    )
    result = LocalASREngine(
        runtime_root=audio_request.audio_path.parents[3],
        backend=backend,
        gpu_lock=lock_state,
        config=resolve_local_config("off"),
    ).transcribe(audio_request)
    assert observed == [(audio_request.audio_path.resolve(), True)]
    assert result.full_text == "完整音频测试"
```

Add tests that cancellation before lock and after backend return raises `ASRCancelledError`, and that backend exceptions become `LocalASRError` without including audio bytes.

- [ ] **Step 2: Run tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr/test_local.py
```

Expected: import fails because `app.asr.local` does not exist.

- [ ] **Step 3: Implement the local adapter**

`LocalASRBackend` must expose:

```python
@dataclass(frozen=True, slots=True)
class LocalBackendResult:
    segments: tuple[ASRSegmentData, ...]
    language: str | None
    model_info: Mapping[str, JSONScalar]


class LocalASRBackend(Protocol):
    def transcribe(
        self, audio_path: Path, config: LocalASRConfig, language_hint: str | None
    ) -> LocalBackendResult: ...
```

`LocalASREngine` must validate the managed audio path, check cancellation, acquire `GpuExclusiveLock` in short timeout loops so cancellation remains responsive, call the backend once with the full path, normalize its segments, and release the lock before returning. It must not import `faster_whisper`, `ctranslate2`, or CUDA packages.

- [ ] **Step 4: Verify local tests and dependency isolation**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr/test_local.py
rg -n "faster_whisper|ctranslate2|torch" backend/app/asr pyproject.toml
.venv\Scripts\ruff.exe check --no-cache backend/app/asr backend/tests/asr
```

Expected: tests pass; `rg` returns no production dependency/import; Ruff passes.

- [ ] **Step 5: Commit Task 2**

```powershell
git add backend/app/asr backend/tests/asr/test_local.py
git commit -m "feat: add pluggable local ASR engine"
```

---

### Task 3: One-Time Upload Approval and Remote Engine

**Files:**
- Create: `backend/app/asr/approval.py`
- Create: `backend/app/asr/remote.py`
- Create: `backend/tests/asr/test_approval.py`
- Create: `backend/tests/asr/test_remote.py`
- Modify: `backend/app/asr/__init__.py`

**Interfaces:**
- Consumes: `ASRRequest`, `OpenAIASRConfig`, validation/build helpers, and HTTPX already present in `pyproject.toml`.
- Produces: `UploadApprovalGate.issue()`, `UploadApprovalGate.consume()`, and `OpenAICompatibleASREngine`.

- [ ] **Step 1: Write failing upload-gate tests**

```python
def test_approval_is_bound_to_task_audio_destination_model_and_type() -> None:
    gate = UploadApprovalGate()
    approval_id = gate.issue(
        task_id=4,
        audio_checksum="abc",
        base_url="https://asr.example.test/v1",
        model_name="whisper-1",
        approved=True,
    )
    gate.consume(
        approval_id,
        task_id=4,
        audio_checksum="abc",
        base_url="https://asr.example.test/v1/",
        model_name="whisper-1",
    )
    with pytest.raises(UploadApprovalError, match="invalid or already consumed"):
        gate.consume(
            approval_id,
            task_id=4,
            audio_checksum="abc",
            base_url="https://asr.example.test/v1",
            model_name="whisper-1",
        )


def test_rejected_approval_is_never_issued() -> None:
    with pytest.raises(UploadApprovalError, match="not approved"):
        UploadApprovalGate().issue(
            task_id=4,
            audio_checksum="abc",
            base_url="https://asr.example.test/v1",
            model_name="whisper-1",
            approved=False,
        )
```

Add mismatch cases for task ID, checksum, normalized Base URL, model, and upload type; each mismatch must consume or invalidate the presented token so it cannot be retried against another target.

- [ ] **Step 2: Run gate tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr/test_approval.py
```

Expected: import fails because `app.asr.approval` does not exist.

- [ ] **Step 3: Implement the in-memory approval gate**

Use `secrets.token_urlsafe(32)` for opaque IDs and a lock-protected dictionary of immutable approval records. Normalize Base URLs with trailing slashes removed and lowercase only the scheme/host through `urllib.parse`; do not lowercase paths. `consume()` must remove the record before comparison, then validate every bound field.

- [ ] **Step 4: Write failing remote-engine tests**

```python
def test_remote_engine_sends_no_request_without_matching_approval(audio_request) -> None:
    requests: list[httpx.Request] = []
    client = httpx.Client(transport=httpx.MockTransport(lambda request: requests.append(request)))
    engine = OpenAICompatibleASREngine(config, gate, client)
    with pytest.raises(UploadApprovalRequiredError):
        engine.transcribe(audio_request)
    assert requests == []


def test_remote_engine_posts_multipart_and_maps_verbose_segments(audio_request) -> None:
    client = httpx.Client(transport=httpx.MockTransport(success_response))
    approval_id = issue_for(audio_request, config)
    result = OpenAICompatibleASREngine(config, gate, client).transcribe(
        audio_request, upload_approval_id=approval_id
    )
    assert result.mode is EngineMode.OPENAI_COMPATIBLE
    assert result.full_text == "第一句\n第二句"
```

The transport callback must assert `POST /v1/audio/transcriptions`, multipart fields `model` and `response_format=verbose_json`, the original complete `.wav` filename, and `Authorization: Bearer ...`. Add tests for a transient `503` retry, non-retryable `400`, malformed JSON/segments, cancellation before upload, and secret removal from exceptions.

- [ ] **Step 5: Implement the OpenAI-compatible client**

`OpenAICompatibleASREngine.transcribe()` must validate the full audio path, calculate SHA-256, require and consume approval before opening an HTTP request, and perform all configured retries inside that one approved operation. Only transport failures, `429`, and `5xx` are retryable. Map verbose JSON `start`/`end` seconds to integer milliseconds and use explicit `confidence` only when present and valid.

- [ ] **Step 6: Verify remote tests and Ruff**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr/test_approval.py backend/tests/asr/test_remote.py
.venv\Scripts\ruff.exe check --no-cache backend/app/asr backend/tests/asr
```

Expected: all tests pass, no real network call occurs, and Ruff passes.

- [ ] **Step 7: Commit Task 3**

```powershell
git add backend/app/asr backend/tests/asr/test_approval.py backend/tests/asr/test_remote.py
git commit -m "feat: gate OpenAI-compatible ASR uploads"
```

---

### Task 4: Atomic ASR Persistence

**Files:**
- Create: `backend/app/asr/repository.py`
- Create: `backend/tests/asr/test_repository.py`
- Modify: `backend/app/asr/__init__.py`

**Interfaces:**
- Consumes: `sessionmaker[Session]`, existing `Video`, `ASRSegment`, and `Transcript` models, plus validated `ASRResult`.
- Produces: `ASRRepository.replace_result(video_id: int, result: ASRResult) -> Transcript`.

- [ ] **Step 1: Write failing repository tests**

```python
def test_replace_result_atomically_replaces_segments_and_updates_latest_transcript(tmp_path) -> None:
    repository, factory, video_id = make_repository(tmp_path / "asr.db")
    existing = seed_transcript(factory, video_id, fused_text="保留融合稿", optimized_text="保留优化稿")
    repository.replace_result(video_id, result_with_text("第一次"))
    repository.replace_result(video_id, result_with_text("第二次"))
    with factory() as session:
        segments = session.scalars(select(ASRSegment).where(ASRSegment.video_id == video_id)).all()
        transcript = session.get(Transcript, existing.id)
        assert [segment.text for segment in segments] == ["第二次"]
        assert transcript.asr_text == "第二次"
        assert transcript.fused_text == "保留融合稿"
        assert transcript.optimized_text == "保留优化稿"


def test_insert_failure_rolls_back_deleted_old_segments(tmp_path) -> None:
    repository, factory, video_id = make_repository(tmp_path / "rollback.db")
    repository.replace_result(video_id, result_with_text("旧结果"))
    install_sqlite_abort_trigger(factory, forbidden_text="触发回滚")
    with pytest.raises(ASRPersistenceError):
        repository.replace_result(video_id, result_with_text("触发回滚"))
    assert load_segment_texts(factory, video_id) == ["旧结果"]
```

Also test creation when no transcript exists, selection of highest transcript ID, missing video rejection, deterministic JSON model information, and failure isolation between two videos.

- [ ] **Step 2: Run repository tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr/test_repository.py
```

Expected: import fails because `app.asr.repository` does not exist.

- [ ] **Step 3: Implement transactional replacement**

Use one `with self._session_factory.begin() as session:` block. Verify the video exists, delete old `ASRSegment` rows, insert all normalized rows, select the highest-ID `Transcript`, create one if absent, and update only `asr_text`, `language`, and `model_info`. Serialize model info with `json.dumps(..., ensure_ascii=True, sort_keys=True)`. Wrap SQLAlchemy failures in `ASRPersistenceError` without leaking SQL parameters.

- [ ] **Step 4: Verify repository and database regressions**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr/test_repository.py backend/tests/db
.venv\Scripts\ruff.exe check --no-cache backend/app/asr backend/tests/asr
```

Expected: ASR repository and all existing database tests pass; no migration is generated.

- [ ] **Step 5: Commit Task 4**

```powershell
git add backend/app/asr backend/tests/asr/test_repository.py
git commit -m "feat: persist ASR results atomically"
```

---

### Task 5: ASR Service, Fallback, and Checkpoints

**Files:**
- Create: `backend/app/asr/service.py`
- Create: `backend/tests/asr/test_service.py`
- Modify: `backend/app/asr/__init__.py`

**Interfaces:**
- Consumes: primary `ASREngine`, optional fallback `ASREngine`, `ASRRepository`, `ASRRequest`, and a cancellation callback.
- Produces: `ASRService.run(request, upload_approval_id=None, cancel_requested=None) -> ASRResult`.

- [ ] **Step 1: Write failing service tests**

```python
def test_service_always_calls_primary_with_complete_audio_and_persists(audio_request) -> None:
    primary = RecordingEngine(result=valid_result("完整音频"))
    service = ASRService(primary, repository, allow_api_fallback=False)
    result = service.run(audio_request)
    assert primary.requests == [audio_request]
    assert result.full_text == "完整音频"
    assert repository.saved == [(audio_request.video_id, result)]


def test_local_failure_does_not_fallback_by_default(audio_request) -> None:
    primary = FailingEngine(LocalASRError("local unavailable"))
    fallback = RecordingEngine(result=valid_result("remote"))
    with pytest.raises(LocalASRError, match="local unavailable"):
        ASRService(primary, repository, fallback=fallback).run(audio_request)
    assert fallback.requests == []


def test_enabled_fallback_still_requires_upload_approval(audio_request) -> None:
    service = ASRService(
        FailingEngine(LocalASRError("local failed")),
        repository,
        fallback=approval_requiring_remote,
        allow_api_fallback=True,
    )
    with pytest.raises(UploadApprovalRequiredError):
        service.run(audio_request)
    assert remote_http_requests == []
```

Add tests for successful approved fallback, cancellation before primary, cancellation after inference but before persistence, primary remote mode without fallback, and no persistence on any engine failure.

- [ ] **Step 2: Run service tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr/test_service.py
```

Expected: import fails because `app.asr.service` does not exist.

- [ ] **Step 3: Implement the orchestration service**

Use this constructor and method shape:

```python
class ASRService:
    def __init__(
        self,
        primary: ASREngine,
        repository: ASRRepository,
        *,
        fallback: ASREngine | None = None,
        allow_api_fallback: bool = False,
    ) -> None: ...

    def run(
        self,
        request: ASRRequest,
        *,
        upload_approval_id: str | None = None,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> ASRResult: ...
```

Check cancellation before primary, after primary/fallback, and immediately before repository replacement. Catch only `LocalASRError` for automatic fallback; validation, cancellation, persistence, and remote errors must never trigger another engine. Do not accept subtitle data or a skip flag.

- [ ] **Step 4: Verify all ASR tests and architecture isolation**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr
.venv\Scripts\ruff.exe check --no-cache backend/app/asr backend/tests/asr
rg -n "app\.asr|app\.media|app\.tasks" backend/app/platforms
```

Expected: all ASR tests pass; Ruff passes; platform search finds no forbidden imports.

- [ ] **Step 5: Commit Task 5**

```powershell
git add backend/app/asr backend/tests/asr/test_service.py
git commit -m "feat: orchestrate ASR engines and fallback"
```

---

### Task 6: Documentation and Full Regression

**Files:**
- Modify: `README.md`
- Modify: `tests/runtime/DependencyManifest.Tests.ps1`
- Modify: `tests/runtime/Documentation.Tests.ps1`
- Test: all existing runtime, backend, lint, frontend, and build checks.

**Interfaces:**
- Consumes: completed ASR package and existing project test scripts.
- Produces: honest documented scope and a dependency guard that prevents accidental heavy-ASR installation.

- [ ] **Step 1: Extend documentation and dependency guard tests first**

Add a documentation assertion requiring the README to contain `离线 ASR 框架已验证` and `真实 GPU ASR 尚未验证`. Require the manifest test to continue rejecting `faster-whisper`, `ctranslate2`, `torch`, `onnxruntime-gpu`, and Playwright while allowing the existing HTTPX dependency. Run:

```powershell
pwsh -NoProfile -File scripts/test-runtime.ps1
```

Expected before changing README: the new README-scope assertion fails because offline ASR verification is undocumented.

- [ ] **Step 2: Update README with exact verified boundaries**

Document that unified contracts, fake local backend, mock HTTP server, upload approval, fallback rules, and transactional persistence are tested. State explicitly that `faster-whisper`, CUDA runtime compatibility, Whisper models, real GPU inference, and real API upload remain uninstalled/unverified. Keep the current note that interface buttons are not connected until batches 09 and 10.

- [ ] **Step 3: Run database initialization and complete regression**

```powershell
pwsh -NoProfile -File scripts/init-database.ps1
pwsh -NoProfile -File scripts/test.ps1
```

Expected: storage tests pass; all backend tests including ASR pass; Ruff passes; Vitest passes; Vite production build passes.

- [ ] **Step 4: Review committed scope and request code review**

```powershell
git diff --check
git status --short
git log --oneline main..HEAD
```

Request a read-only review over `main..HEAD`. Fix every Critical or Important issue using a failing regression test before merge, then rerun `scripts/test.ps1`.

- [ ] **Step 5: Commit Task 6**

```powershell
git add README.md tests/runtime/DependencyManifest.Tests.ps1 tests/runtime/Documentation.Tests.ps1
git commit -m "test: verify offline ASR engine framework"
```

- [ ] **Step 6: Merge and verify on main**

Fast-forward merge the reviewed branch to `main`, run `scripts/init-database.ps1` and `scripts/test.ps1` in the formal project directory, then clean the project-local worktree only after both succeed. Do not install optional ASR dependencies during merge verification.
