# Volcengine ASR Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a secure Volcengine Recording Recognition 2.0 provider and a user-triggered paid connection test to the Windows desktop application.

**Architecture:** Keep the existing unified `ASREngine` boundary and add a focused Python `VolcengineASREngine` that posts Base64 audio to the standard submit endpoint and polls the query endpoint with the same task ID. Extend desktop configuration with a backward-compatible provider discriminator, keep Access Token in Electron `safeStorage`, and route unsaved connection-test credentials through IPC to a loopback-only backend endpoint that reuses the same Volcengine client and result parser.

**Tech Stack:** Python 3.11, FastAPI, httpx, pytest, Electron 43, TypeScript, Vue 3, Vitest, PyInstaller, electron-builder.

## Global Constraints

- Implement only Volcengine now; preserve extension points for other providers.
- Use `https://openspeech.bytedance.com/api/v3/auc/bigmodel/submit` and `/query` with resource ID `volc.seedasr.auc`; set request-body `model_name` to `bigmodel`.
- Do not download Whisper, CUDA, Ollama, Chromium, or any large model.
- Never write Access Token to configuration JSON, logs, command-line arguments, task errors, or frontend responses.
- Connection testing must be a real, user-confirmed ASR call using a bundled short Chinese WAV, never user media.
- Existing local and OpenAI-compatible configurations must continue to load without user migration.
- All implementation follows red-green-refactor: every production behavior first needs a test that fails for the expected missing behavior.

---

## File Structure

- Create `backend/app/asr/volcengine.py`: Volcengine configuration, request, response mapping, retry, cancellation, and redacted error translation.
- Create `backend/tests/asr/test_volcengine.py`: protocol-level tests with `httpx.MockTransport`.
- Create `backend/app/asr/assets/connection-test.wav`: tiny spoken-Chinese fixture used only by explicit connection tests.
- Modify `backend/app/engine_config.py`: provider-aware runtime choice and legacy API migration.
- Modify `backend/app/pipeline/assembly.py`: select local, OpenAI-compatible, or Volcengine engine.
- Modify `backend/app/main.py`: loopback desktop-only connection-test endpoint.
- Modify `backend/tests/test_engine_config.py`, `backend/tests/pipeline/test_assembly.py`, and `backend/tests/test_health.py`: configuration, assembly, and endpoint coverage.
- Modify `desktop/src/config-store.ts`: provider-aware persisted types and encrypted Volcengine token storage.
- Modify `desktop/src/ipc.ts`, `desktop/src/preload.cts`, `desktop/src/main.ts`, and `frontend/src/desktop.ts`: validation and connection-test bridge.
- Modify `desktop/tests/config-store.test.ts`, `desktop/tests/ipc.test.ts`, and `desktop/tests/main-lifecycle.test.ts`: migration, secrecy, and forwarding coverage.
- Modify `frontend/src/components/DesktopSetupWizard.vue`, `frontend/src/components/DesktopSettings.vue`, and `frontend/src/styles.css`: provider selector, Volcengine fields, confirmation, progress, and results.
- Modify `frontend/src/components/DesktopSetupWizard.test.ts` and `frontend/src/components/DesktopSettings.test.ts`: form and connection-test behavior.
- Modify `packaging/backend.spec`: bundle the connection-test WAV.

### Task 1: Provider-aware configuration and backward-compatible desktop storage

**Files:**
- Modify: `backend/app/engine_config.py`
- Modify: `backend/tests/test_engine_config.py`
- Modify: `desktop/src/config-store.ts`
- Modify: `desktop/src/ipc.ts`
- Test: `desktop/tests/config-store.test.ts`
- Test: `desktop/tests/ipc.test.ts`

**Interfaces:**
- Produces Python `EngineRuntimeChoice(mode: str, provider: str, base_url: str | None, model: str | None, app_id: str | None, resource_id: str | None, api_key: SecretStr | None, allow_upload: bool)` where ASR providers are `local`, `openai_compatible`, and `volcengine`.
- Produces TypeScript `AsrEngineChoice` / `AsrEngineInput` discriminated unions.
- Preserves legacy `{mode: 'api', baseUrl, model, hasKey}` as `provider: 'openai_compatible'`.

- [ ] **Step 1: Write failing backend configuration tests**

```python
def test_engine_config_parses_volcengine_asr() -> None:
    config = EngineRuntimeConfig.from_json(
        json.dumps({
            "asr": {
                "mode": "api",
                "provider": "volcengine",
                "app_id": "5722013751",
                "resource_id": "volc.seedasr.auc",
                "allow_upload": True,
            },
            "llm": {"mode": "local"},
        }),
        asr_api_key="access-token",
        llm_api_key=None,
    )
    assert config.asr.provider == "volcengine"
    assert config.asr.app_id == "5722013751"
    assert config.asr.api_key.get_secret_value() == "access-token"

def test_legacy_api_config_remains_openai_compatible() -> None:
    # Existing payload has no provider field.
    assert parsed.asr.provider == "openai_compatible"
```

- [ ] **Step 2: Run the focused backend test and verify RED**

Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_engine_config.py -q`

Expected: FAIL because `EngineRuntimeChoice` has no `provider` or `app_id`.

- [ ] **Step 3: Write failing desktop migration and validation tests**

```typescript
it('migrates legacy api ASR to the OpenAI-compatible provider', async () => {
  expect((await store.load()).asr).toMatchObject({ provider: 'openai_compatible' })
})

it('accepts Volcengine only with app id, token, resource and upload consent', () => {
  expect(validateSetupInput({
    dataRoot: 'E:\\Data',
    asr: { provider: 'volcengine', appId: '5722013751', accessToken: 'token', resourceId: 'volc.seedasr.auc', allowUpload: true },
    llm: { mode: 'local' },
  }).asr).toMatchObject({ provider: 'volcengine' })
})
```

- [ ] **Step 4: Run desktop tests and verify RED**

Run: `npm test -- --run tests/config-store.test.ts tests/ipc.test.ts` from `desktop`.

Expected: FAIL because the provider union and Volcengine fields do not exist.

- [ ] **Step 5: Implement minimal provider unions, parsing, migration, and validation**

```python
@dataclass(frozen=True, slots=True)
class EngineRuntimeChoice:
    mode: str
    provider: str = "local"
    base_url: str | None = None
    model: str | None = None
    app_id: str | None = None
    resource_id: str | None = None
    api_key: SecretStr | None = None
    allow_upload: bool = False
```

```typescript
export type AsrEngineInput =
  | { provider: 'local' }
  | { provider: 'openai_compatible'; baseUrl: string; model: string; apiKey: string; allowUpload: boolean }
  | { provider: 'volcengine'; appId: string; accessToken: string; resourceId: 'volc.seedasr.auc'; allowUpload: boolean }
```

Store the Volcengine Access Token through the existing encrypted `asr` secret slot; only `hasKey: true` is public.

- [ ] **Step 6: Run both focused suites and verify GREEN**

Run both commands from Steps 2 and 4. Expected: all selected tests pass with no secret in serialized config fixtures.

- [ ] **Step 7: Commit Task 1**

```powershell
git add backend/app/engine_config.py backend/tests/test_engine_config.py desktop/src/config-store.ts desktop/src/ipc.ts desktop/tests/config-store.test.ts desktop/tests/ipc.test.ts
git commit -m "feat: add provider-aware ASR configuration"
```

### Task 2: Volcengine protocol engine

**Files:**
- Create: `backend/app/asr/volcengine.py`
- Create: `backend/tests/asr/test_volcengine.py`
- Modify: `backend/app/asr/__init__.py`

**Interfaces:**
- Consumes: `ASRRequest`, `ASRResult`, `UploadApprovalGate`, and `EngineMode.OPENAI_COMPATIBLE` compatibility storage.
- Produces: `VolcengineASRConfig` and `VolcengineASREngine.transcribe(request: ASRRequest, *, cancel_requested: Callable[[], bool] | None = None, upload_approval_id: str | None = None) -> ASRResult`.

- [ ] **Step 1: Write failing request and mapping tests**

```python
def test_volcengine_posts_base64_audio_and_maps_utterances(tmp_path: Path) -> None:
    # MockTransport asserts X-Api-App-Key, X-Api-Access-Key,
    # X-Api-Resource-Id, UUID request id, sequence -1, and audio.data.
    result = engine.transcribe(request, upload_approval_id=approval)
    assert [(s.start_ms, s.end_ms, s.text) for s in result.segments] == [
        (120, 860, "测试连接"),
    ]
```

Also add one focused test each for: missing approval sends no request; `20000003` maps to a silent-audio error; authentication/resource/limit codes become actionable Chinese; 429/5xx retry only to configured maximum; cancellation stops before retry; invalid payload fails; token never appears in `str(error)`.

- [ ] **Step 2: Run the engine test and verify RED**

Run: `.venv\Scripts\python.exe -m pytest backend/tests/asr/test_volcengine.py -q`

Expected: collection FAIL because `app.asr.volcengine` does not exist.

- [ ] **Step 3: Implement the minimal engine**

```python
@dataclass(frozen=True, slots=True)
class VolcengineASRConfig:
    app_id: str
    access_token: SecretStr = field(repr=False)
    resource_id: str = "volc.seedasr.auc"
    submit_endpoint: str = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/submit"
    query_endpoint: str = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/query"
    timeout_seconds: float = 300.0
    max_retries: int = 2

class VolcengineASREngine:
    def transcribe(self, request: ASRRequest, *, cancel_requested=None, upload_approval_id=None) -> ASRResult:
        audio_path = validate_audio_path(self.runtime_root, request.audio_path)
        cancellation_check = cancel_requested or (lambda: False)
        self._require_upload_approval(request, audio_path, upload_approval_id)
        self._checkpoint(cancellation_check)
        response = self._post_audio(audio_path, cancellation_check)
        self._checkpoint(cancellation_check)
        return self._parse_response(response)
```

Implement `_require_upload_approval` with the existing checksum-bound `UploadApprovalGate`, submit Base64 audio with `model_name=bigmodel`, poll the query endpoint using the same task ID, parse the final response with `build_result`, and preserve cancellation and timeout checks throughout. Set request body flags `enable_itn`, `enable_punc`, and `enable_ddc` to true. Interpret `start_time` / `end_time` as milliseconds. Keep the endpoint and token out of raised raw response bodies.

- [ ] **Step 4: Run focused engine tests and verify GREEN**

Run the command from Step 2. Expected: all Volcengine tests pass and MockTransport recorded no external traffic.

- [ ] **Step 5: Run existing remote engine tests for regression**

Run: `.venv\Scripts\python.exe -m pytest backend/tests/asr/test_remote.py backend/tests/asr/test_service.py -q`

Expected: all pass.

- [ ] **Step 6: Commit Task 2**

```powershell
git add backend/app/asr/volcengine.py backend/app/asr/__init__.py backend/tests/asr/test_volcengine.py
git commit -m "feat: add Volcengine recording ASR engine"
```

### Task 3: Pipeline assembly and real connection-test backend

**Files:**
- Create: `backend/app/asr/assets/connection-test.wav`
- Modify: `backend/app/pipeline/assembly.py`
- Modify: `backend/app/main.py`
- Modify: `backend/tests/pipeline/test_assembly.py`
- Modify: `backend/tests/test_health.py`
- Modify: `packaging/backend.spec`

**Interfaces:**
- Consumes: `EngineRuntimeChoice(mode='api', provider='volcengine', app_id=<non-empty string>, resource_id='volc.seedasr.auc', api_key=<SecretStr>, allow_upload=True)` and `VolcengineASREngine`.
- Produces: loopback-only `POST /api/desktop/asr/test-connection` returning `{ok: true, text: string}` or a sanitized FastAPI error.

- [ ] **Step 1: Write failing assembly tests**

```python
def test_factory_builds_volcengine_engine(tmp_path: Path) -> None:
    components = factory_with_volcengine(tmp_path).create()
    assert isinstance(components.asr.primary, VolcengineASREngine)
```

Assert the upload approval issuer binds `base_url` to the fixed Volcengine endpoint and `model_name` to the resource ID.

- [ ] **Step 2: Run assembly tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest backend/tests/pipeline/test_assembly.py -q`

Expected: FAIL because the factory only branches on `mode == 'api'` and always creates OpenAI-compatible ASR.

- [ ] **Step 3: Add the bundled short Chinese WAV and failing endpoint tests**

Generate once on Windows with `System.Speech.Synthesis.SpeechSynthesizer`, speaking “测试连接成功”, then keep the asset under 100 KiB:

```powershell
New-Item -ItemType Directory -Force backend/app/asr/assets | Out-Null
Add-Type -AssemblyName System.Speech
$speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$speaker.SetOutputToWaveFile((Join-Path (Resolve-Path backend/app/asr/assets) 'connection-test.wav'))
$speaker.Speak('测试连接成功')
$speaker.Dispose()
if ((Get-Item backend/app/asr/assets/connection-test.wav).Length -ge 102400) { throw '测试音频必须小于 100 KiB' }
```

The endpoint test replaces the real engine client with MockTransport and asserts the decoded `audio.data` equals the bundled file bytes.

```python
def test_desktop_asr_connection_uses_bundled_audio_and_returns_text(client) -> None:
    response = client.post("/api/desktop/asr/test-connection", json={
        "provider": "volcengine", "app_id": "app", "access_token": "token",
        "resource_id": "volc.seedasr.auc", "confirm_charge": True,
    })
    assert response.json() == {"ok": True, "text": "测试连接成功"}
```

Add rejection tests for `confirm_charge != true`, missing fields, non-desktop application mode, and sanitized provider failures.

- [ ] **Step 4: Run endpoint tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_health.py -q`

Expected: FAIL with HTTP 404 for the missing endpoint.

- [ ] **Step 5: Implement provider assembly and connection-test service**

Refactor only enough to share `create_volcengine_engine(runtime_root: Path, app_id: str, access_token: SecretStr, resource_id: str, approval_gate: UploadApprovalGate, client: httpx.Client) -> VolcengineASREngine` between task ASR assembly and the endpoint. Issue a one-use upload approval for the bundled file; do not persist results in the ASR repository. Guard the endpoint with a `desktop_mode` flag passed by `build_desktop_app`, and never include request credentials in exceptions.

- [ ] **Step 6: Bundle and verify the WAV**

Add `(project / 'backend' / 'app' / 'asr' / 'assets', 'app/asr/assets')` to PyInstaller `datas`. Run the tests from Steps 2 and 4 and verify GREEN.

- [ ] **Step 7: Commit Task 3**

```powershell
git add backend/app/asr/assets/connection-test.wav backend/app/pipeline/assembly.py backend/app/main.py backend/tests/pipeline/test_assembly.py backend/tests/test_health.py packaging/backend.spec
git commit -m "feat: connect Volcengine ASR to desktop pipeline"
```

### Task 4: Desktop IPC and Vue settings experience

**Files:**
- Modify: `desktop/src/ipc.ts`
- Modify: `desktop/src/preload.cts`
- Modify: `desktop/src/main.ts`
- Modify: `frontend/src/desktop.ts`
- Modify: `frontend/src/components/DesktopSetupWizard.vue`
- Modify: `frontend/src/components/DesktopSettings.vue`
- Modify: `frontend/src/styles.css`
- Test: `desktop/tests/ipc.test.ts`
- Test: `desktop/tests/main-lifecycle.test.ts`
- Test: `frontend/src/components/DesktopSetupWizard.test.ts`
- Test: `frontend/src/components/DesktopSettings.test.ts`

**Interfaces:**
- Produces `desktop.testAsrConnection(input) -> Promise<{ok: true; text: string}>`.
- The main process forwards only to the currently running random-port loopback backend.

- [ ] **Step 1: Write failing desktop IPC forwarding tests**

```typescript
it('requires explicit charge confirmation and forwards Volcengine credentials only to loopback', async () => {
  await handler({}, { provider: 'volcengine', appId: 'app', accessToken: 'token', confirmCharge: true })
  expect(testConnection).toHaveBeenCalledWith(expect.objectContaining({ accessToken: 'token' }))
})
```

Also assert no channel returns the Access Token and errors replace token text with `<redacted>`.

- [ ] **Step 2: Run desktop focused tests and verify RED**

Run: `npm test -- --run tests/ipc.test.ts tests/main-lifecycle.test.ts` from `desktop`.

Expected: FAIL because `desktop:test-asr-connection` is unregistered.

- [ ] **Step 3: Write failing Vue provider and connection-test tests**

```typescript
it('tests Volcengine only after cost confirmation', async () => {
  await wrapper.get('[data-testid="asr-provider"]').setValue('volcengine')
  await wrapper.get('[data-testid="test-volcengine"]').trigger('click')
  expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('产生一次'))
  expect(testAsrConnection).toHaveBeenCalled()
})
```

Cover setup wizard fields, settings with saved token placeholder, canceled confirmation sends no call, progress disables the button, success text, and sanitized failure text.

- [ ] **Step 4: Run frontend focused tests and verify RED**

Run: `npm test -- --run src/components/DesktopSetupWizard.test.ts src/components/DesktopSettings.test.ts` from `frontend`.

Expected: FAIL because the provider selector and test button do not exist.

- [ ] **Step 5: Implement IPC bridge and loopback forwarding**

Add `testAsrConnection` to preload and frontend types. `main.ts` uses the active random origin and `fetch` to the backend endpoint with a timeout; it must reject when no backend is active or the origin is not `http://127.0.0.1:<port>`.

- [ ] **Step 6: Implement the Vue provider selector and test states**

Use one ASR provider `<select>` in both components. Show only provider-specific fields. Before the test call, run `window.confirm('测试连接会上传内置短音频，并产生一次很小的语音识别调用，是否继续？')`. Do not save on test success. Keep LLM controls unchanged.

- [ ] **Step 7: Run focused desktop and frontend suites and verify GREEN**

Run Steps 2 and 4 commands. Expected: all selected tests pass.

- [ ] **Step 8: Commit Task 4**

```powershell
git add desktop/src/ipc.ts desktop/src/preload.cts desktop/src/main.ts desktop/tests/ipc.test.ts desktop/tests/main-lifecycle.test.ts frontend/src/desktop.ts frontend/src/components/DesktopSetupWizard.vue frontend/src/components/DesktopSettings.vue frontend/src/components/DesktopSetupWizard.test.ts frontend/src/components/DesktopSettings.test.ts frontend/src/styles.css
git commit -m "feat: add Volcengine ASR settings and connection test"
```

### Task 5: Full verification, installer, and installed-app smoke test

**Files:**
- Modify only if verification exposes a regression.
- Output: `.runtime/build/release/视频文字稿工作台-0.1.0-x64.exe`

**Interfaces:**
- Consumes all previous tasks.
- Produces a verified Windows installer and evidence report.

- [ ] **Step 1: Run backend tests and lint**

Run:

```powershell
.venv\Scripts\python.exe -m pytest backend/tests -q
.venv\Scripts\ruff.exe check --no-cache backend
```

Expected: zero failures and zero lint errors.

- [ ] **Step 2: Run frontend tests and production build**

Run from `frontend`:

```powershell
npm test
npm run build
```

Expected: zero failed tests and Vite exits 0.

- [ ] **Step 3: Run desktop tests, typecheck, and build**

Run from `desktop`:

```powershell
npm test
npm run typecheck
npm run build
```

Expected: zero failed tests, type errors, or build errors.

- [ ] **Step 4: Build the Windows installer without downloading models**

Run: `pwsh -NoProfile -File scripts/build-desktop.ps1 -Installer`

Expected: PyInstaller and electron-builder exit 0; no Whisper/CUDA/Ollama/Chromium download appears in output.

- [ ] **Step 5: Validate packaged backend and desktop startup**

Install to a temporary test directory, launch the installed app hidden, read its random loopback origin from the process/startup probe, and request `/api/health`. Verify HTTP 200, `status == 'ok'`, the default Electron menu is absent, the settings page exposes all three ASR providers, and opening the Volcengine panel does not trigger a network request until the user confirms the connection test. Do not enter a real token during this smoke test.

- [ ] **Step 6: Record installer metadata and clean residual processes**

Run `Get-Item` and `Get-FileHash -Algorithm SHA256` on the installer. Stop only the exact smoke-test process IDs created in Step 5. Report absolute path, byte size, MiB size, SHA256, backend health, desktop launch, and test totals.

- [ ] **Step 7: Commit verification-related fixes only if required**

If verification required a code change, rerun the failed command and then the full suite that owns it. Stage only the exact files changed for that verified fix and commit them with `git commit -m "fix: resolve Volcengine packaging regressions"`. If no verification fix was needed, do not create an empty commit.

