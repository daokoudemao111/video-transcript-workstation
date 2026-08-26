from __future__ import annotations

from collections.abc import Callable

from app.fusion.engine import FusionEngine
from app.fusion.errors import FusionCancelledError
from app.fusion.repository import FusionRepository
from app.fusion.types import FusionResult


class FusionService:
    def __init__(self, engine: FusionEngine, repository: FusionRepository) -> None:
        self._engine = engine
        self._repository = repository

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

    @staticmethod
    def _check_cancelled(cancel_requested: Callable[[], bool] | None) -> None:
        if cancel_requested is not None and cancel_requested():
            raise FusionCancelledError("字幕与语音识别融合已取消")
