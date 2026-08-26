# Task Pipeline and Transcript Workbench Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make task commands schedule a real staged local pipeline and replace the right-side placeholder with four transcript views plus manual optimized-text editing.

**Architecture:** A lightweight readiness gate runs before any network or media work, then a lazy component factory assembles the existing platform, media, ASR, and fusion services for one deterministic `TranscriptionPipeline`. FastAPI owns the local executor and transcript repository, while Vue polls active tasks and reads one aggregate transcript endpoint.

**Tech Stack:** Python 3.11, FastAPI, SQLAlchemy 2, SQLite, httpx, yt-dlp CLI, FFmpeg, optional lazy faster-whisper, Vue 3, TypeScript, Vite, Vitest, pytest, Ruff.

## Global Constraints

- Missing local ASR must fail before metadata resolution, subtitle retrieval, media download, FFmpeg, or upload.
- Do not install or download faster-whisper, CTranslate2, CUDA components, Whisper models, Ollama, or Playwright.
- Never pass a public Whisper model name to faster-whisper; load only an explicit directory below `.runtime/models/whisper` with local-files-only behavior.
- Default execution is local. Remote ASR, remote LLM, fallback, and uploads remain disabled.
- Platform adapters must not import task, media, ASR, fusion, or transcript modules.
- Full audio ASR is mandatory before fusion even when platform subtitles exist.
- Source subtitles, ASR segments, fused segments, and conflicts are read-only through this batch's API.
- Manual optimized-text saves may modify only `Transcript.optimized_text`.
- All generated data and caches remain inside the E-drive project `.runtime` tree.
- Every production behavior must be observed failing in an automated test before implementation.
- Real GPU ASR and real end-to-end video transcription remain unverified until dependencies and a model are separately approved and installed.

---

### Task 1: Local Pipeline Readiness Gate

**Files:**
- Create: `backend/app/pipeline/__init__.py`
- Create: `backend/app/pipeline/errors.py`
- Create: `backend/app/pipeline/readiness.py`
- Modify: `backend/app/core/config.py`
- Create: `backend/tests/pipeline/__init__.py`
- Create: `backend/tests/pipeline/test_readiness.py`
- Modify: `backend/tests/test_config.py`

**Interfaces:**
- Consumes: `Settings.runtime_root`, project paths, `importlib.util.find_spec`.
- Produces: `ReadinessIssue(code: str, message: str)`, `PipelineReadiness.check() -> tuple[ReadinessIssue, ...]`, and `PipelineReadiness.require_ready() -> None` raising `PipelineUnavailableError`.
- Adds settings: `yt_dlp_path`, `whisper_model_name`, `whisper_model_dir`, and `task_max_workers`.

- [ ] **Step 1: Write failing settings and readiness tests**

Add tests equivalent to:

```python
def test_default_model_path_stays_in_runtime(tmp_path: Path) -> None:
    settings = Settings(project_root=tmp_path)
    assert settings.whisper_model_name == "large-v3"
    assert settings.whisper_model_dir == (
        settings.runtime_root / "models" / "whisper" / "large-v3"
    )
    assert settings.yt_dlp_path == tmp_path / ".venv" / "Scripts" / "yt-dlp.exe"


def test_missing_asr_is_reported_before_media_tools(tmp_path: Path) -> None:
    settings = Settings(
        project_root=tmp_path,
        ffmpeg_path=tmp_path / "missing-ffmpeg.exe",
        ffprobe_path=tmp_path / "missing-ffprobe.exe",
    )
    readiness = PipelineReadiness(
        settings,
        module_available=lambda name: False,
    )

    issues = readiness.check()

    assert issues[0].code == "asr_package_missing"
    with pytest.raises(PipelineUnavailableError, match="未下载视频"):
        readiness.require_ready()


def test_ready_requires_explicit_local_model_files(tmp_path: Path) -> None:
    settings = ready_settings(tmp_path)
    settings.whisper_model_dir.mkdir(parents=True)
    for name in ("model.bin", "config.json", "tokenizer.json"):
        (settings.whisper_model_dir / name).write_bytes(b"fixture")
    touch_tools(settings)

    assert PipelineReadiness(
        settings, module_available=lambda name: name == "faster_whisper"
    ).check() == ()
```

Also assert: `task_max_workers >= 1`; a C-drive model override is rejected by `Settings`; missing model is reported before missing yt-dlp/FFmpeg; readiness does not create directories or files; and a complete issue message contains no C-drive cache path.

- [ ] **Step 2: Run the tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/pipeline/test_readiness.py backend/tests/test_config.py
```

Expected: import or constructor failures because pipeline readiness and new settings do not exist.

- [ ] **Step 3: Implement settings and readiness**

Use these contracts:

```python
@dataclass(frozen=True, slots=True)
class ReadinessIssue:
    code: str
    message: str


class PipelineUnavailableError(RuntimeError):
    pass


class PipelineReadiness:
    REQUIRED_MODEL_FILES = ("model.bin", "config.json", "tokenizer.json")

    def __init__(
        self,
        settings: Settings,
        *,
        module_available: Callable[[str], bool] | None = None,
    ) -> None:
        self._settings = settings
        self._module_available = module_available or (
            lambda name: importlib.util.find_spec(name) is not None
        )

    def check(self) -> tuple[ReadinessIssue, ...]:
        issues: list[ReadinessIssue] = []
        if not self._module_available("faster_whisper"):
            issues.append(ReadinessIssue(
                "asr_package_missing",
                "本地语音识别尚未安装，未下载视频；安装后可重试任务",
            ))
        elif any(
            not (self._settings.whisper_model_dir / name).is_file()
            for name in self.REQUIRED_MODEL_FILES
        ):
            issues.append(ReadinessIssue(
                "asr_model_missing",
                "本地 Whisper 模型尚未安装，未下载视频；安装后可重试任务",
            ))
        if not self._settings.yt_dlp_path.is_file():
            issues.append(ReadinessIssue(
                "yt_dlp_missing",
                "项目内 yt-dlp 不可用，未下载视频；修复后可重试任务",
            ))
        if not all(
            path is not None and path.is_file()
            for path in (self._settings.ffmpeg_path, self._settings.ffprobe_path)
        ):
            issues.append(ReadinessIssue(
                "ffmpeg_missing",
                "FFmpeg 尚未配置或文件不存在，未下载视频；修复后可重试任务",
            ))
        return tuple(issues)

    def require_ready(self) -> None:
        issues = self.check()
        if issues:
            raise PipelineUnavailableError(issues[0].message)
```

Resolve `whisper_model_dir` with `ensure_inside_runtime()`. Resolve `yt_dlp_path` under the project root and reject a configured path outside the E-drive project. Validate `task_max_workers` in `[1, 8]`. Check package, model, yt-dlp, FFmpeg, and FFprobe without importing faster-whisper or writing anything. Use these first messages:

```python
"本地语音识别尚未安装，未下载视频；安装后可重试任务"
"本地 Whisper 模型尚未安装，未下载视频；安装后可重试任务"
"项目内 yt-dlp 不可用，未下载视频；修复后可重试任务"
"FFmpeg 尚未配置或文件不存在，未下载视频；修复后可重试任务"
```

- [ ] **Step 4: Verify GREEN and lint**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/pipeline/test_readiness.py backend/tests/test_config.py
.venv\Scripts\python.exe -m ruff check --no-cache backend/app/pipeline backend/app/core/config.py backend/tests/pipeline backend/tests/test_config.py
```

Expected: readiness/config tests pass and Ruff reports `All checks passed!`.

- [ ] **Step 5: Commit Task 1**

```powershell
git add backend/app/pipeline backend/app/core/config.py backend/tests/pipeline backend/tests/test_config.py
git commit -m "feat: gate local transcription readiness"
```

---

### Task 2: Runtime Platform Clients and Subtitle Captures

**Files:**
- Create: `backend/app/platforms/runtime.py`
- Create: `backend/app/platforms/subtitles.py`
- Modify: `backend/app/platforms/security.py`
- Modify: `backend/app/platforms/__init__.py`
- Create: `backend/tests/platforms/test_runtime.py`
- Create: `backend/tests/platforms/test_subtitle_repository.py`
- Modify: `backend/tests/platforms/test_registry.py`

**Interfaces:**
- Consumes: `ProcessRunner`, `ResolverFailure`, existing public-address validation, `SubtitleDocument`, and SQLAlchemy models.
- Produces: `YtDlpMetadataResolver.extract(url)`, `PublicSubtitleFetcher.fetch(url)`, and `SubtitleRepository.capture(video_id, document) -> SubtitleSource` where `document` may be `None`.

- [ ] **Step 1: Write failing resolver and secure-fetch tests**

Cover exact command construction and classifications:

```python
def test_metadata_resolver_uses_json_without_downloading(tmp_path: Path) -> None:
    runner = RecordingRunner(stdout='{"id":"BV1","title":"标题"}')
    resolver = YtDlpMetadataResolver(
        tmp_path / ".venv" / "Scripts" / "yt-dlp.exe",
        tmp_path / ".runtime",
        runner,
    )

    payload = resolver.extract("https://www.bilibili.com/video/BV1xx411c7mD")

    assert payload["id"] == "BV1"
    assert runner.arguments[1:5] == [
        "--no-config", "--skip-download", "--no-playlist", "--dump-single-json"
    ]
    assert "--cache-dir" in runner.arguments
    assert "--output" not in runner.arguments
```

Also test malformed JSON, login required, verification required, rate limiting, not found, and sanitized generic failures. Add secure subtitle tests for HTTP(S)-only URLs, credentials rejection, DNS-private rejection, maximum three redirects, 5 MiB response limit, five-second timeout, and successful UTF-8 text retrieval using an injected pinned-address transport.

- [ ] **Step 2: Write failing subtitle repository tests**

```python
def test_capture_persists_timeline_and_keeps_history(factory, video_id) -> None:
    repository = SubtitleRepository(factory)
    first = repository.capture(video_id, document("旧字幕"))
    latest = repository.capture(video_id, document("新字幕"))

    assert latest.id > first.id
    assert persisted_segment_texts(factory, latest.id) == ["新字幕"]
    assert persisted_segment_texts(factory, first.id) == ["旧字幕"]


def test_no_subtitle_capture_prevents_stale_reuse(factory, video_id) -> None:
    repository = SubtitleRepository(factory)
    repository.capture(video_id, document("旧字幕"))
    empty = repository.capture(video_id, None)

    assert empty.source_type == "none"
    assert persisted_segment_texts(factory, empty.id) == []
    assert FusionRepository(factory).load_input(video_id).platform_segments == ()
```

Also test seconds-to-milliseconds rounding, invalid ranges/text rejection, missing video, and rollback on segment insert failure.

- [ ] **Step 3: Run tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/platforms/test_runtime.py backend/tests/platforms/test_subtitle_repository.py
```

Expected: imports fail because runtime clients and subtitle repository do not exist.

- [ ] **Step 4: Implement runtime clients and capture repository**

Use:

```python
class YtDlpMetadataResolver:
    def extract(self, url: str) -> Mapping[str, Any]:
        try:
            result = self._runner.run(
                [
                    str(self._executable),
                    "--no-config",
                    "--skip-download",
                    "--no-playlist",
                    "--dump-single-json",
                    "--cache-dir",
                    str(self._runtime_root / "cache" / "yt-dlp"),
                    url,
                ],
                stage="resolve platform metadata",
                sensitive_values=[url],
            )
            payload = json.loads(result.stdout)
        except ProcessExecutionError as error:
            raise classify_resolver_error(error.stderr) from None
        except (json.JSONDecodeError, TypeError):
            raise ResolverFailure("response", "yt-dlp returned invalid JSON") from None
        if not isinstance(payload, Mapping):
            raise ResolverFailure("response", "yt-dlp JSON root is not an object")
        return payload


class PublicSubtitleFetcher:
    def fetch(self, url: str) -> str:
        return fetch_public_text(
            url,
            transport=self._transport,
            max_redirects=3,
            max_bytes=5 * 1024 * 1024,
        )


class SubtitleRepository:
    def capture(
        self, video_id: int, document: SubtitleDocument | None
    ) -> SubtitleSource:
        with self._session_factory.begin() as session:
            if session.get(Video, video_id) is None:
                raise SubtitlePersistenceError("视频不存在，无法保存平台字幕")
            source = SubtitleSource(
                video_id=video_id,
                source_type=document.source_kind if document else "none",
                language=document.language if document else None,
                raw_content=None,
            )
            session.add(source)
            session.flush()
            for index, item in enumerate(document.segments if document else ()):
                start_ms = round(item.start_seconds * 1000)
                end_ms = round(item.end_seconds * 1000)
                text = item.text.strip()
                if start_ms < 0 or end_ms <= start_ms or not text:
                    raise SubtitlePersistenceError(
                        f"第 {index + 1} 个平台字幕段无效"
                    )
                session.add(SubtitleSegment(
                    source_id=source.id,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    text=text,
                    confidence=item.confidence,
                ))
            return source
```

Extend `security.py` with a pinned-address GET transport that revalidates every redirect, reads at most `5 * 1024 * 1024` bytes, rejects a larger `Content-Length` before reading, and never uses proxy environment variables. Map process errors to `ResolverFailure` using only bounded sanitized stderr. `SubtitleRepository.capture()` uses one `session_factory.begin()` transaction and always inserts a source row, using `source_type="none"` for no subtitle.

- [ ] **Step 5: Verify platform tests and isolation**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/platforms backend/tests/fusion/test_repository.py
.venv\Scripts\python.exe -m ruff check --no-cache backend/app/platforms backend/tests/platforms
rg -n "app\.(tasks|media|asr|fusion|transcripts|pipeline)" backend/app/platforms
```

Expected: tests and Ruff pass; the final search returns no matches.

- [ ] **Step 6: Commit Task 2**

```powershell
git add backend/app/platforms backend/tests/platforms
git commit -m "feat: resolve runtime platform inputs"
```

---

### Task 3: Explicit Offline faster-whisper Backend

**Files:**
- Create: `backend/app/asr/faster_whisper_backend.py`
- Modify: `backend/app/asr/__init__.py`
- Create: `backend/tests/asr/test_faster_whisper_backend.py`
- Modify: `tests/runtime/DependencyManifest.Tests.ps1`

**Interfaces:**
- Consumes: `LocalASRBackend`, `LocalBackendResult`, `LocalASRConfig`, and an explicit model directory.
- Produces: `FasterWhisperBackend.transcribe(audio_path, config, language_hint) -> LocalBackendResult`.

- [ ] **Step 1: Write failing lazy-backend tests**

```python
def test_backend_loads_only_explicit_local_model_path(tmp_path: Path) -> None:
    model_dir = create_model_fixture(tmp_path / ".runtime" / "models" / "whisper" / "large-v3")
    loader = RecordingLoader()
    backend = FasterWhisperBackend(tmp_path / ".runtime", model_dir, loader=loader)

    result = backend.transcribe(audio_fixture(tmp_path), local_config(), "zh")

    assert loader.model_arguments[0] == str(model_dir)
    assert loader.model_keywords["local_files_only"] is True
    assert loader.transcribe_keywords == {
        "audio": str(audio_fixture(tmp_path)),
        "batch_size": 8,
        "language": "zh",
        "vad_filter": True,
    }
    assert [segment.text for segment in result.segments] == ["第一句", "第二句"]
```

Also test: model path outside runtime is rejected; the model name is never passed to the loader; import failure raises `LocalASRComponentMissingError` with Chinese text; CUDA initialization errors map to `LocalASRCudaError`; timestamps convert to milliseconds; empty output remains subject to existing ASR validation; and raw exception details are not exposed.

- [ ] **Step 2: Run tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr/test_faster_whisper_backend.py
```

Expected: import fails because the backend does not exist.

- [ ] **Step 3: Implement a lazy loader**

Use an injectable loader protocol and default loader that imports only inside `load()`:

```python
class FasterWhisperBackend:
    def __init__(
        self,
        runtime_root: Path,
        model_dir: Path,
        *,
        loader: FasterWhisperLoader | None = None,
    ) -> None:
        self._runtime_root = runtime_root.resolve()
        self._model_dir = ensure_inside_runtime(
            self._runtime_root, model_dir, "Whisper model directory"
        )
        self._loader = loader or ImportingFasterWhisperLoader()

    def transcribe(
        self,
        audio_path: Path,
        config: LocalASRConfig,
        language_hint: str | None,
    ) -> LocalBackendResult:
        try:
            pipeline = self._loader.load(
                str(self._model_dir),
                device=config.device,
                compute_type=config.compute_type,
                local_files_only=True,
            )
            segments, info = pipeline.transcribe(
                audio=str(audio_path),
                batch_size=config.batch_size,
                language=language_hint,
                vad_filter=True,
            )
            mapped = tuple(
                ASRSegmentData(
                    start_ms=round(item.start * 1000),
                    end_ms=round(item.end * 1000),
                    text=item.text.strip(),
                    confidence=None,
                )
                for item in segments
                if item.text.strip()
            )
        except ModuleNotFoundError:
            raise LocalASRComponentMissingError(
                "本地语音识别组件尚未安装"
            ) from None
        except LocalASRError:
            raise
        except Exception:
            raise LocalASRCudaError("本地语音识别初始化或推理失败") from None
        return LocalBackendResult(
            segments=mapped,
            language=getattr(info, "language", language_hint),
            model_info={"backend": "faster-whisper", "offline": True},
        )
```

The default loader creates `WhisperModel(str(model_dir), device=config.device, compute_type=config.compute_type, local_files_only=True)` and wraps it in `BatchedInferencePipeline`. Do not add faster-whisper to `pyproject.toml` in this batch. Keep the dependency-manifest test rejecting accidental heavy packages.

- [ ] **Step 4: Verify ASR regression and dependency guard**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/asr
pwsh -NoProfile -File scripts/test-runtime.ps1
.venv\Scripts\python.exe -m ruff check --no-cache backend/app/asr backend/tests/asr
```

- [ ] **Step 5: Commit Task 3**

```powershell
git add backend/app/asr backend/tests/asr tests/runtime/DependencyManifest.Tests.ps1
git commit -m "feat: add offline faster-whisper adapter"
```

---

### Task 4: Staged Transcription Pipeline

**Files:**
- Create: `backend/app/pipeline/components.py`
- Create: `backend/app/pipeline/repository.py`
- Create: `backend/app/pipeline/service.py`
- Modify: `backend/app/pipeline/__init__.py`
- Modify: `backend/app/tasks/executor.py`
- Create: `backend/tests/pipeline/test_repository.py`
- Create: `backend/tests/pipeline/test_service.py`
- Modify: `backend/tests/tasks/test_executor.py`

**Interfaces:**
- Consumes: readiness, adapters, subtitle repository, media downloader, FFmpeg processor, ASR service, fusion service, and task context.
- Produces: `PipelineComponents`, `PipelineComponentsFactory.create()`, `PipelineRepository`, and callable `TranscriptionPipeline(context) -> None`.
- Adds `TaskContext.interruption_requested() -> bool` without changing state.

- [ ] **Step 1: Write failing interruption and pipeline-order tests**

```python
def test_missing_readiness_stops_before_component_creation(repository, task_id) -> None:
    factory = RecordingComponentFactory()
    pipeline = TranscriptionPipeline(
        PipelineRepository(repository.session_factory),
        FailingReadiness("本地语音识别尚未安装，未下载视频；安装后可重试任务"),
        factory,
    )

    with pytest.raises(PipelineUnavailableError):
        pipeline(task_context(task_id))

    assert factory.create_calls == 0


def test_pipeline_runs_complete_asr_before_fusion(repository, task_id) -> None:
    components = RecordingComponents()
    pipeline = TranscriptionPipeline(
        PipelineRepository(repository.session_factory),
        ReadyReadiness(),
        StaticComponentFactory(components),
    )

    pipeline(task_context(task_id))

    assert components.events == [
        "metadata", "subtitles", "download", "extract_audio", "asr", "merge"
    ]
    assert components.asr_request.audio_path == components.audio.path
    assert components.fusion_video_id == components.video_database_id
```

Also test progress values exactly `[0.02, 0.08, 0.18, 0.38, 0.55, 0.82, 0.96]`, platform selection by stored URL, no-subtitle continuation, artifact paths/checksums saved only after complete results, retry cache reuse delegated to media components, and stage-specific Chinese error conversion.

- [ ] **Step 2: Write failing pause/cancel boundary tests**

Use blocking recording components. Request pause or cancel while download/ASR is running, assert `TaskContext.interruption_requested()` becomes true, make the fake raise the matching cancellation error, and assert the next context checkpoint transitions to `PAUSED` or `CANCELLED` without calling later components.

- [ ] **Step 3: Run tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/pipeline/test_repository.py backend/tests/pipeline/test_service.py backend/tests/tasks/test_executor.py
```

Expected: imports and missing method assertions fail.

- [ ] **Step 4: Implement repository, component bundle, and coordinator**

Use:

```python
@dataclass(frozen=True, slots=True)
class PipelineComponents:
    adapters: PlatformAdapterRegistry
    subtitles: SubtitleRepository
    downloader: YtDlpDownloader
    audio: FfmpegProcessor
    asr: ASRService
    fusion: FusionService


class PipelineComponentsFactory(Protocol):
    def create(self) -> PipelineComponents:
        raise NotImplementedError


class TranscriptionPipeline:
    STAGES = (
        ("preflight", 0.02),
        ("metadata", 0.08),
        ("subtitles", 0.18),
        ("download", 0.38),
        ("extract_audio", 0.55),
        ("asr", 0.82),
        ("merge", 0.96),
    )

    def __call__(self, context: TaskContext) -> None:
        context.checkpoint("preflight", 0.0)
        self._readiness.require_ready()
        context.checkpoint("preflight", 0.02)
        components = self._component_factory.create()
        task_video = self._repository.load(context.task_id)
        adapter = components.adapters.for_url(task_video.video.url)
        descriptor = adapter.resolve_video(task_video.video.url)
        self._repository.update_video(task_video.video.id, descriptor)
        context.checkpoint("metadata", 0.08)
        components.subtitles.capture(
            task_video.video.id, adapter.fetch_subtitles(descriptor)
        )
        context.checkpoint("subtitles", 0.18)
        media = components.downloader.download(
            descriptor, cancel_requested=context.interruption_requested
        )
        self._repository.save_artifact(context.task_id, ArtifactKind.VIDEO, media)
        context.checkpoint("download", 0.38)
        audio = components.audio.extract_audio(
            descriptor.platform,
            descriptor.video_id,
            media.path,
            cancel_requested=context.interruption_requested,
        )
        self._repository.save_artifact(context.task_id, ArtifactKind.AUDIO, audio)
        context.checkpoint("extract_audio", 0.55)
        components.asr.run(
            ASRRequest(context.task_id, task_video.video.id, audio.path, "zh"),
            cancel_requested=context.interruption_requested,
        )
        context.checkpoint("asr", 0.82)
        components.fusion.run(
            task_video.video.id,
            cancel_requested=context.interruption_requested,
        )
        context.checkpoint("merge", 0.96)
```

`PipelineRepository` loads task/video, updates video descriptor fields, and upserts complete `Artifact` rows by `(task_id, kind)` in short transactions. Validate artifact paths with `ensure_inside_runtime()` before persistence. Translate only expected domain boundaries; unexpected exceptions remain for `LocalTaskExecutor` to isolate and fail safely.

For `ProcessCancelledError`, `ASRCancelledError`, or `FusionCancelledError`, immediately call `context.checkpoint(current_stage, current_progress)` so the existing control flags perform the pause/cancel transition.

- [ ] **Step 5: Verify pipeline, media, ASR, fusion, and executor tests**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/pipeline backend/tests/tasks backend/tests/media backend/tests/asr backend/tests/fusion
.venv\Scripts\python.exe -m ruff check --no-cache backend/app/pipeline backend/app/tasks backend/tests/pipeline backend/tests/tasks
```

- [ ] **Step 6: Commit Task 4**

```powershell
git add backend/app/pipeline backend/app/tasks/executor.py backend/tests/pipeline backend/tests/tasks/test_executor.py
git commit -m "feat: orchestrate local transcription pipeline"
```

---

### Task 5: Executor-backed FastAPI Task Commands

**Files:**
- Create: `backend/app/pipeline/assembly.py`
- Create: `backend/app/tasks/controller.py`
- Modify: `backend/app/main.py`
- Modify: `backend/app/tasks/__init__.py`
- Create: `backend/tests/pipeline/test_assembly.py`
- Modify: `backend/tests/test_task_api.py`
- Modify: `backend/tests/tasks/test_app_recovery.py`

**Interfaces:**
- Consumes: settings, session factory, `TranscriptionPipeline`, and `LocalTaskExecutor`.
- Produces: `DefaultPipelineComponentsFactory`, `TaskController`, and application-owned executor lifecycle.

- [ ] **Step 1: Write failing lazy-assembly tests**

```python
def test_default_factory_constructor_has_no_runtime_side_effects(tmp_path: Path) -> None:
    runner = RecordingRunner()
    loader = RecordingLoader()

    DefaultPipelineComponentsFactory(
        settings(tmp_path),
        session_factory(tmp_path),
        process_runner=runner,
        faster_whisper_loader=loader,
    )

    assert runner.calls == []
    assert loader.calls == []


def test_create_uses_explicit_local_services(ready_runtime) -> None:
    components = DefaultPipelineComponentsFactory(
        ready_runtime.settings,
        ready_runtime.session_factory,
        process_runner=ready_runtime.runner,
        subtitle_fetcher=ready_runtime.fetcher,
        faster_whisper_loader=ready_runtime.loader,
    ).create()

    assert components.asr.allow_api_fallback is False
    assert components.asr.fallback is None
    assert components.downloader.cache.runtime_root == ready_runtime.settings.runtime_root
```

The test must inspect injected fakes only; it must not import faster-whisper, access a platform, or spawn a process.

- [ ] **Step 2: Replace direct command API tests with executor tests**

Inject a recording executor into `create_app()` and assert:

```python
def test_start_and_paused_start_delegate_to_executor(app_with_recording_executor) -> None:
    waiting = post("/api/tasks/1/start")
    paused = post("/api/tasks/2/start")
    assert waiting.status_code == paused.status_code == 202
    assert executor.events == ["submit:1", "resume:2"]


def test_retry_reschedules_failed_task(app_with_recording_executor) -> None:
    response = post("/api/tasks/3/retry")
    assert response.status_code == 202
    assert executor.events == ["retry:3"]
```

Also cover cooperative pause/cancel, waiting cancel, batch isolation, 404/409 mapping, no nondeterministic status body, executor shutdown in lifespan, and recovery before accepting commands.

- [ ] **Step 3: Run tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/pipeline/test_assembly.py backend/tests/test_task_api.py backend/tests/tasks/test_app_recovery.py
```

Expected: missing assembly/controller imports and direct repository mutation assertions fail.

- [ ] **Step 4: Implement assembly, controller, and app lifespan**

Use an executor protocol in `tasks/controller.py`:

```python
class TaskExecutor(Protocol):
    def submit(self, task_id: int) -> Future[None]:
        raise NotImplementedError

    def resume(self, task_id: int) -> Future[None]:
        raise NotImplementedError

    def pause(self, task_id: int) -> None:
        raise NotImplementedError

    def cancel(self, task_id: int) -> None:
        raise NotImplementedError

    def retry(self, task_id: int) -> Future[None]:
        raise NotImplementedError


class TaskController:
    def start(self, task_id: int) -> None:
        status = self._repository.get(task_id).status
        if status is TaskStatus.WAITING:
            self._executor.submit(task_id)
        elif status is TaskStatus.PAUSED:
            self._executor.resume(task_id)
        else:
            raise InvalidTaskTransition(
                f"Task is {status.value}; cannot apply START"
            )
```

Return HTTP 202 with `{"accepted": true, "task_id": task_id}` for scheduled commands. `create_app()` accepts an optional injected executor for tests. Production creates one with `settings.task_max_workers`; only application-owned executors are shut down by lifespan.

- [ ] **Step 5: Verify API and task regression**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/test_task_api.py backend/tests/tasks backend/tests/pipeline
.venv\Scripts\python.exe -m ruff check --no-cache backend/app/main.py backend/app/tasks backend/app/pipeline backend/tests/test_task_api.py
```

- [ ] **Step 6: Commit Task 5**

```powershell
git add backend/app/main.py backend/app/tasks backend/app/pipeline/assembly.py backend/tests/test_task_api.py backend/tests/tasks backend/tests/pipeline/test_assembly.py
git commit -m "feat: schedule tasks through local executor"
```

---

### Task 6: Transcript Detail and Manual Optimized Text API

**Files:**
- Create: `backend/app/transcripts/__init__.py`
- Create: `backend/app/transcripts/errors.py`
- Create: `backend/app/transcripts/types.py`
- Create: `backend/app/transcripts/repository.py`
- Modify: `backend/app/main.py`
- Create: `backend/tests/transcripts/__init__.py`
- Create: `backend/tests/transcripts/test_repository.py`
- Create: `backend/tests/test_transcript_api.py`

**Interfaces:**
- Consumes: task/video, latest subtitle capture, ASR segments, latest transcript, fused segments, and conflicts.
- Produces: `TranscriptRepository.get_detail(task_id) -> TranscriptDetail` and `save_optimized(task_id, text) -> str | None`.

- [ ] **Step 1: Write failing aggregate repository tests**

```python
def test_detail_maps_all_four_views_and_conflicts(seeded_transcript) -> None:
    detail = TranscriptRepository(seeded_transcript.factory).get_detail(
        seeded_transcript.task_id
    )

    assert [item.text for item in detail.platform.segments] == ["平台字幕"]
    assert [item.text for item in detail.asr.segments] == ["语音识别"]
    assert detail.fused.text == "融合原始稿"
    assert detail.fused.conflicts[0].platform_text == "平台候选"
    assert detail.fused.conflicts[0].asr_text == "ASR候选"
    assert detail.optimized.text == "手工优化稿"


def test_valid_empty_detail_has_specific_messages(factory, task_id) -> None:
    detail = TranscriptRepository(factory).get_detail(task_id)
    assert detail.platform.empty_message == "尚未读取到平台字幕"
    assert detail.asr.empty_message == "尚未完成完整音频识别"
    assert detail.fused.empty_message == "尚未生成融合原始稿"
    assert detail.optimized.empty_message == "尚未保存优化稿"
```

Also test newest subtitle/transcript selection, deterministic timeline ordering, malformed `model_info` becoming an empty mapping, removal of metadata keys containing `key`, `token`, `secret`, `authorization`, or `cookie`, and missing task.

- [ ] **Step 2: Write failing optimized-text isolation tests**

```python
def test_save_optimized_changes_only_optimized_text(seeded_transcript) -> None:
    before = source_snapshot(seeded_transcript.factory)
    saved = TranscriptRepository(seeded_transcript.factory).save_optimized(
        seeded_transcript.task_id, "  手工内容\n保留内部格式  "
    )
    assert saved == "手工内容\n保留内部格式"
    assert source_snapshot(seeded_transcript.factory) == before


def test_empty_optimized_text_clears_value(factory, task_id) -> None:
    repository = TranscriptRepository(factory)
    repository.save_optimized(task_id, "existing")
    assert repository.save_optimized(task_id, "   ") is None
```

Also reject non-string JSON, more than 2,000,000 Unicode characters, and missing task. Prove rollback preserves old optimized text on database failure.

- [ ] **Step 3: Run tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/transcripts backend/tests/test_transcript_api.py
```

Expected: transcript package and endpoints are missing.

- [ ] **Step 4: Implement immutable view types and repository**

Define focused frozen dataclasses:

```python
@dataclass(frozen=True, slots=True)
class TimelineSegmentView:
    start_ms: int
    end_ms: int
    text: str
    confidence: float | None
    source: str | None = None
    has_conflict: bool = False


@dataclass(frozen=True, slots=True)
class TranscriptDetail:
    task_id: int
    video_id: str
    platform: TranscriptView
    asr: TranscriptView
    fused: FusedTranscriptView
    optimized: TranscriptView
    language: str | None
    model_info: Mapping[str, JSONScalar]
```

Use read-only sessions for detail and one `session_factory.begin()` transaction for optimized saves. Create a transcript row only when saving non-empty optimized text and no transcript exists. Convert database exceptions to `TranscriptPersistenceError("保存优化稿失败，旧内容已保留")` without SQL details.

- [ ] **Step 5: Add FastAPI endpoints**

Add:

```python
@app.get("/api/tasks/{task_id}/transcript")
def transcript_detail(task_id: int) -> dict[str, object]:
    try:
        detail = transcript_repository.get_detail(task_id)
    except TranscriptNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return asdict(detail)


class OptimizedTranscriptRequest(BaseModel):
    text: str = Field(max_length=2_000_000)


@app.put("/api/tasks/{task_id}/transcript/optimized")
def save_optimized(
    task_id: int, payload: OptimizedTranscriptRequest
) -> dict[str, object]:
    try:
        text = transcript_repository.save_optimized(task_id, payload.text)
    except TranscriptNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except TranscriptPersistenceError as error:
        raise HTTPException(status_code=500, detail=str(error)) from error
    return {"text": text}
```

Return 404 for missing task, 422 for schema validation, and 500 with the safe persistence message for transactional failure.

- [ ] **Step 6: Verify transcript, ASR, and fusion repositories**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/transcripts backend/tests/test_transcript_api.py backend/tests/asr/test_asr_repository.py backend/tests/fusion/test_repository.py
.venv\Scripts\python.exe -m ruff check --no-cache backend/app/transcripts backend/tests/transcripts backend/tests/test_transcript_api.py backend/app/main.py
```

- [ ] **Step 7: Commit Task 6**

```powershell
git add backend/app/transcripts backend/app/main.py backend/tests/transcripts backend/tests/test_transcript_api.py
git commit -m "feat: expose transcript workspace API"
```

---

### Task 7: Four-view Transcript Workspace and Live Polling

**Files:**
- Create: `frontend/src/components/TranscriptPanel.vue`
- Create: `frontend/src/components/TranscriptPanel.test.ts`
- Create: `frontend/src/composables/useTaskPolling.ts`
- Create: `frontend/src/composables/useTaskPolling.test.ts`
- Modify: `frontend/src/api.ts`
- Modify: `frontend/src/api.test.ts`
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/App.test.ts`
- Modify: `frontend/src/styles.css`

**Interfaces:**
- Consumes: transcript detail/save endpoints and existing task list.
- Produces: `getTranscript(taskId)`, `saveOptimizedTranscript(taskId, text)`, a two-second non-overlapping task poller, and `TranscriptPanel`.

- [ ] **Step 1: Write failing API client tests**

Add exact TypeScript contracts for `TimelineSegment`, `TranscriptConflict`, `TranscriptView`, `FusedTranscriptView`, and `TranscriptDetail`. Test:

```typescript
it('loads transcript detail and saves optimized text', async () => {
  fetchMock
    .mockResolvedValueOnce(jsonResponse(transcriptFixture))
    .mockResolvedValueOnce(jsonResponse({ text: '手工优化稿' }))

  expect(await getTranscript(7)).toEqual(transcriptFixture)
  expect(await saveOptimizedTranscript(7, '手工优化稿')).toBe('手工优化稿')
  expect(fetchMock.mock.calls[1]).toEqual([
    '/api/tasks/7/transcript/optimized',
    expect.objectContaining({ method: 'PUT' }),
  ])
})
```

- [ ] **Step 2: Write failing poller tests with fake timers**

Prove: immediate first refresh; two-second interval only while processing; no overlapping refresh promises; stop on no processing tasks; cleanup on unmount; and refresh errors are reported without replacing an active mutation error.

- [ ] **Step 3: Write failing transcript panel tests**

Cover:

```typescript
it('switches four views and highlights unresolved conflicts', async () => {
  const wrapper = mount(TranscriptPanel, { props: { detail: transcriptFixture } })
  expect(wrapper.get('[data-testid="tab-platform"]').text()).toContain('平台字幕')
  await wrapper.get('[data-testid="tab-fused"]').trigger('click')
  expect(wrapper.get('[data-testid="conflict-1"]').text()).toContain('平台候选')
  expect(wrapper.get('[data-testid="conflict-1"]').text()).toContain('ASR候选')
})


it('copies fused text and saves only on command', async () => {
  const wrapper = mount(TranscriptPanel, { props: { detail: transcriptFixture } })
  await wrapper.get('[data-testid="tab-optimized"]').trigger('click')
  await wrapper.get('[data-testid="copy-fused"]').trigger('click')
  expect(wrapper.emitted('save')).toBeUndefined()
  await wrapper.get('[data-testid="save-optimized"]').trigger('click')
  expect(wrapper.emitted('save')).toEqual([[transcriptFixture.fused.text]])
})
```

Also test timestamp formatting, optional confidence, every empty message, loading/error states, dirty/saving/saved states, clear save, and the in-app unsaved-change confirmation before changing task or discarding edits.

- [ ] **Step 4: Run frontend tests and verify RED**

```powershell
pwsh -NoProfile -File scripts/test-frontend.ps1 --run
```

Expected: missing imports/components and failed placeholder assertions.

- [ ] **Step 5: Implement client, poller, and panel**

Use a segmented tab control, timestamped unframed rows, and an inline conflict band. Keep the editor in the right panel rather than a modal. Use familiar Save/Copy icons from the existing icon library if present; if no icon library exists, use concise text commands rather than adding a dependency in this batch.

The poller API is:

```typescript
export function useTaskPolling(
  refresh: () => Promise<void>,
  hasProcessingTasks: () => boolean,
  intervalMs = 2000,
): { start: () => void; stop: () => void }
```

It schedules the next timeout only after the current promise settles.

- [ ] **Step 6: Integrate App selection and async mutations**

`App.vue` loads transcript detail whenever `detailId` changes, refreshes it after task polling while selected work is processing, and passes `save` events to `saveOptimizedTranscript`. Keep request IDs so stale detail responses cannot replace a newly selected task. Replace the transcript placeholder with `TranscriptPanel` and preserve existing three-column layout and keyboard focus states.

- [ ] **Step 7: Verify frontend tests and production build**

```powershell
pwsh -NoProfile -File scripts/test-frontend.ps1 --run
pwsh -NoProfile -File scripts/build-frontend.ps1
```

Expected: all Vitest files pass and Vite production build exits 0.

- [ ] **Step 8: Commit Task 7**

```powershell
git add frontend/src
git commit -m "feat: add transcript detail workspace"
```

---

### Task 8: Documentation, Review, Full Regression, and Local Merge

**Files:**
- Modify: `README.md`
- Modify: `tests/runtime/Documentation.Tests.ps1`
- Modify only if a discovered regression requires it: focused production/test files from Tasks 1-7.

**Interfaces:**
- Consumes: completed pipeline/API/UI behavior.
- Produces: honest verified/unverified documentation and a reviewed, fully tested branch.

- [ ] **Step 1: Write failing documentation assertions**

Require README to contain these exact phrases:

```powershell
'后台任务管线已接通'
'缺少本地 ASR 时不会下载视频'
'四类文字内容读取与手工优化稿已验证'
'真实 GPU ASR 和真实视频全流程仍未验证'
```

Run `pwsh -NoProfile -File scripts/test-runtime.ps1` and verify the documentation test fails before README changes.

- [ ] **Step 2: Update README without overstating verification**

Document: real executor-backed commands, preflight behavior, stage names, retry/cache behavior, four transcript tabs, manual optimized text, test-only full pipeline with fakes, absent heavy dependencies, and exact next approval required before model installation. Do not state that a public Bilibili/Douyin video has completed ASR or fusion.

- [ ] **Step 3: Run focused architecture checks**

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 backend/tests/pipeline backend/tests/platforms backend/tests/asr backend/tests/fusion backend/tests/transcripts backend/tests/test_task_api.py backend/tests/test_transcript_api.py
.venv\Scripts\python.exe -m ruff check --no-cache backend backend/tests
rg -n "app\.(tasks|media|asr|fusion|transcripts|pipeline)" backend/app/platforms
```

Expected: tests/Ruff pass and platform adapter isolation search has no matches.

- [ ] **Step 4: Run full project verification**

```powershell
pwsh -NoProfile -File scripts/test.ps1
git diff --check
git status --short
```

Expected: runtime tests, all backend tests, Ruff, all frontend tests, and Vite build pass; only planned files remain modified.

- [ ] **Step 5: Perform local browser verification without real processing**

Start the existing local services and use seeded local transcript/task data only. Verify: task start with missing ASR becomes failed with the exact no-download message; task list polls; all four tabs render; unresolved conflict shows both candidates; copy/edit/save/clear optimized text survives refresh; no browser console error occurs. Do not install Playwright or claim real video processing. If browser tooling is unavailable, report this check as unperformed and ask the user to perform the same checklist at `http://127.0.0.1:5173/`.

- [ ] **Step 6: Request read-only code review**

Review `main..HEAD` against the design for readiness ordering, no-download proof, SSRF/redirect safety, subprocess cancellation, task lifecycle races, transaction isolation, source immutability, secret filtering, polling cleanup, and missing tests. Every Critical or Important finding gets a failing regression test before its fix, followed by `scripts/test.ps1`.

- [ ] **Step 7: Commit documentation and review fixes**

```powershell
git add README.md tests/runtime/Documentation.Tests.ps1 backend frontend
git commit -m "test: verify local task pipeline workbench"
```

- [ ] **Step 8: Fast-forward merge and verify main**

Fast-forward the reviewed branch to `main`, run `pwsh -NoProfile -File scripts/test.ps1` in the main project directory, keep current services running unless their loaded code must be restarted, then remove the project-local worktree and merged branch. Do not install optional inference or browser components.

## Self-Review Record

- Spec coverage: readiness, lazy assembly, secure platform inputs, subtitle history/no-subtitle capture, explicit offline model loading, staged orchestration, task lifecycle, transcript aggregate/save isolation, polling, four views, conflict display, manual editing, storage, security, documentation, and verification all map to explicit tasks.
- Placeholder scan: no TBD/TODO, generic “handle errors,” undefined later decision, or unnamed production interface remains.
- Type consistency: Tasks 4-6 consume the exact settings, readiness, component, executor, repository, and transcript contracts introduced earlier; Task 7 matches Task 6 endpoint payloads.
- Scope: automatic LLM optimization, remote services, exports, settings UI, favorites, model installation, and real GPU/video validation remain excluded.
