# 任务状态机与本地执行器实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为每个转写任务提供可持久化、可恢复、可暂停、可取消、可重试且互不阻塞的本地执行基础。

**Architecture:** 状态转换集中在纯 Python 状态机；SQLAlchemy 仓储用短事务保存任务和事件。`LocalTaskExecutor` 使用 `ThreadPoolExecutor` 调度任务，处理器通过协作式检查点响应暂停/取消；本地 ASR/LLM 共享进程级 GPU 锁，后续平台、媒体和推理模块通过协议注入，不耦合执行器。

**Tech Stack:** Python 3.11、SQLAlchemy 2、SQLite、`concurrent.futures`、`threading`、pytest。

## Global Constraints

- SQLite 是任务状态事实来源；事件通知不能代替数据库状态。
- 应用启动时遗留 `processing` 任务必须恢复为 `waiting` 并记录恢复事件。
- 单个任务异常只影响自身；执行器必须持久化脱敏错误并继续调度其他任务。
- 暂停和取消采用协作式检查点；不得强杀 Python 线程。
- 本批次不安装 CUDA、Whisper、Ollama、模型、FFmpeg、yt-dlp 或其他新依赖。
- 所有新增测试先失败后实现；测试临时数据库使用 E 盘 `.runtime/temp`。

---

### Task 1: 纯状态机与控制信号

**Files:**
- Create: `backend/app/tasks/state_machine.py`
- Test: `backend/tests/tasks/test_state_machine.py`

**Interfaces:**
- `TaskStatus` 继续复用 `app.db.types.TaskStatus`。
- `transition(current: TaskStatus, event: TaskCommand) -> TaskStatus`。
- `TaskCommand` 值为 `START`, `PAUSE`, `RESUME`, `SUCCEED`, `FAIL`, `CANCEL`, `RETRY`, `RECOVER`。
- 非法转换抛出 `InvalidTaskTransition`，错误包含当前状态和命令。

- [ ] 写测试覆盖合法转换、非法转换、失败重试回等待、处理中恢复回等待。
- [ ] 运行 `pwsh -NoProfile -File scripts/test-backend.ps1 -- backend/tests/tasks/test_state_machine.py`，确认模块缺失导致失败。
- [ ] 实现最小枚举、转换表和异常。
- [ ] 运行测试确认通过，再提交 `feat: add task state machine`。

### Task 2: 任务仓储与重启恢复

**Files:**
- Create: `backend/app/tasks/repository.py`
- Create: `backend/app/tasks/__init__.py`
- Test: `backend/tests/tasks/test_repository.py`
- Modify: `backend/app/db/models/tasks.py` only if query/update helpers require explicit relationships.

**Interfaces:**
- `TaskRepository(session_factory)`。
- `create(video_id) -> TranscriptionTask`，重复视频任务返回已有任务而不是新增。
- `get(task_id)`, `list(status=None)`, `command(task_id, command)`, `record_event(task_id, event_type, message)`。
- `recover_processing() -> int` 将 `processing` 改为 `waiting`，清除控制标志并写入 `recovered` 事件。
- 所有方法在短事务内提交；API 不暴露密钥或内部异常堆栈。

- [ ] 写测试验证任务去重、事件顺序、恢复数量、恢复后状态和失败信息保留。
- [ ] 运行该测试确认仓储模块缺失失败。
- [ ] 实现仓储并复用现有 SQLite session factory。
- [ ] 运行任务仓储和全部数据库测试，再提交 `feat: add task repository and recovery`。

### Task 3: 协作式执行器与失败隔离

**Files:**
- Create: `backend/app/tasks/executor.py`
- Test: `backend/tests/tasks/test_executor.py`

**Interfaces:**
- `TaskHandler = Callable[[TaskContext], None]`。
- `TaskContext.checkpoint(stage: str, progress: float) -> None`：持久化阶段和进度，暂停时抛 `TaskPaused`，取消时抛 `TaskCancelled`。
- `LocalTaskExecutor(repository, handler, max_workers=2)`。
- `submit(task_id)`, `start_all()`, `pause(task_id)`, `resume(task_id)`, `cancel(task_id)`, `retry(task_id)`, `shutdown(wait=True)`。
- handler 抛出异常时任务变为 `failed`，错误写入任务；其他任务继续执行。

- [ ] 写测试验证并发任务、暂停检查点、取消、失败隔离、单独重试和 shutdown 等待。
- [ ] 运行测试确认执行器缺失失败。
- [ ] 用 `ThreadPoolExecutor` 实现最小执行器；每个任务只允许一个 future。
- [ ] 运行测试和 ruff，再提交 `feat: add local task executor`。

### Task 4: GPU 互斥与综合验证

**Files:**
- Create: `backend/app/tasks/gpu_lock.py`
- Create: `backend/tests/tasks/test_gpu_lock.py`
- Modify: `scripts/test.ps1`
- Modify: `README.md`

**Interfaces:**
- `GpuExclusiveLock.acquire(timeout=None)` 上下文管理器；同一进程内 ASR/LLM 不能同时持有锁。
- 测试用两个线程和事件证明第二个持有者必须等待，释放后才能进入。
- 综合入口继续运行运行护栏、后端测试、ruff；不启动真实推理。

- [ ] 写 GPU 锁并发测试，确认缺失失败。
- [ ] 实现基于 `threading.Lock` 的可测试锁。
- [ ] 更新 README 说明当前任务执行器仍为本地占位处理器，不代表已安装 ASR/LLM。
- [ ] 运行 `pwsh -NoProfile -File scripts/test.ps1`，确认全绿。
- [ ] 提交 `test: verify task execution foundation`。

## Completion Gate

- 状态转换和非法操作有自动化测试。
- 重启恢复将遗留处理中任务转为等待，并保留事件历史。
- 暂停、取消、重试和失败隔离有自动化测试。
- 两个本地 GPU 使用者不能同时进入临界区。
- 完整后端和运行护栏测试通过；无新大型依赖下载。
