from __future__ import annotations

from collections.abc import Callable

import pytest
from app.fusion import (
    FusedSegmentData,
    FusedSource,
    FusionCancelledError,
    FusionInput,
    FusionResult,
    FusionSegmentInput,
    FusionService,
    SegmentSource,
)


def valid_input() -> FusionInput:
    return FusionInput(
        platform_segments=(
            FusionSegmentInput(0, 800, "平台字幕", SegmentSource.PLATFORM),
        ),
        asr_segments=(
            FusionSegmentInput(0, 800, "语音识别", SegmentSource.ASR, 0.9),
        ),
    )


def valid_result() -> FusionResult:
    return FusionResult(
        segments=(
            FusedSegmentData(
                0,
                800,
                "融合结果",
                FusedSource.MATCHED,
                0.8,
                False,
            ),
        ),
        conflicts=(),
        fused_text="融合结果",
        algorithm_info={"version": 1},
    )


class RecordingRepository:
    def __init__(
        self,
        loaded: FusionInput,
        *,
        load_error: Exception | None = None,
        save_error: Exception | None = None,
    ) -> None:
        self.loaded = loaded
        self.load_error = load_error
        self.save_error = save_error
        self.events: list[str] = []
        self.saved: list[tuple[int, FusionResult]] = []

    def load_input(self, video_id: int) -> FusionInput:
        self.events.append(f"load:{video_id}")
        if self.load_error is not None:
            raise self.load_error
        return self.loaded

    def replace_result(self, video_id: int, result: FusionResult) -> object:
        self.events.append(f"save:{video_id}")
        if self.save_error is not None:
            raise self.save_error
        self.saved.append((video_id, result))
        return object()


class RecordingFusionEngine:
    def __init__(
        self, result: FusionResult, *, error: Exception | None = None
    ) -> None:
        self.result = result
        self.error = error
        self.inputs: list[
            tuple[tuple[FusionSegmentInput, ...], tuple[FusionSegmentInput, ...]]
        ] = []

    def fuse(
        self,
        platform_segments: tuple[FusionSegmentInput, ...],
        asr_segments: tuple[FusionSegmentInput, ...],
    ) -> FusionResult:
        self.inputs.append((platform_segments, asr_segments))
        if self.error is not None:
            raise self.error
        return self.result


def cancel_at_checkpoint(number: int) -> Callable[[], bool]:
    calls = 0

    def check() -> bool:
        nonlocal calls
        calls += 1
        return calls == number

    return check


def test_service_loads_fuses_and_persists_in_order() -> None:
    repository = RecordingRepository(valid_input())
    engine = RecordingFusionEngine(valid_result())

    result = FusionService(engine, repository).run(video_id=7)

    assert repository.events == ["load:7", "save:7"]
    assert engine.inputs == [
        (repository.loaded.platform_segments, repository.loaded.asr_segments)
    ]
    assert repository.saved == [(7, result)]


@pytest.mark.parametrize("cancel_at", [1, 2, 3])
def test_cancellation_never_persists_partial_result(cancel_at: int) -> None:
    repository = RecordingRepository(valid_input())
    engine = RecordingFusionEngine(valid_result())

    with pytest.raises(FusionCancelledError, match="融合已取消"):
        FusionService(engine, repository).run(
            7, cancel_requested=cancel_at_checkpoint(cancel_at)
        )

    assert repository.saved == []
    assert "save:7" not in repository.events


def test_engine_failure_propagates_without_save() -> None:
    repository = RecordingRepository(valid_input())
    engine = RecordingFusionEngine(valid_result(), error=RuntimeError("fusion failed"))

    with pytest.raises(RuntimeError, match="fusion failed"):
        FusionService(engine, repository).run(7)

    assert repository.events == ["load:7"]
    assert repository.saved == []


def test_load_failure_skips_engine_and_save() -> None:
    repository = RecordingRepository(
        valid_input(), load_error=RuntimeError("load failed")
    )
    engine = RecordingFusionEngine(valid_result())

    with pytest.raises(RuntimeError, match="load failed"):
        FusionService(engine, repository).run(7)

    assert engine.inputs == []
    assert repository.events == ["load:7"]
    assert repository.saved == []


def test_save_failure_is_not_retried() -> None:
    repository = RecordingRepository(
        valid_input(), save_error=RuntimeError("save failed")
    )
    engine = RecordingFusionEngine(valid_result())

    with pytest.raises(RuntimeError, match="save failed"):
        FusionService(engine, repository).run(7)

    assert repository.events == ["load:7", "save:7"]
    assert repository.saved == []
