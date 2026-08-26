from pathlib import Path

import pytest
from app.asr.errors import ASRInputError, ASRResultError
from app.asr.types import ASRRequest, ASRResult, ASRSegmentData
from app.asr.validation import (
    build_result,
    normalize_segments,
    validate_audio_path,
    validate_result,
)
from app.db.types import EngineMode


def test_audio_request_requires_existing_wav_inside_runtime(tmp_path: Path) -> None:
    runtime = tmp_path / ".runtime"
    audio = runtime / "media" / "audio" / "bilibili" / "BV1.wav"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"audio")
    request = ASRRequest(task_id=7, video_id=3, audio_path=audio, language_hint="zh")

    assert validate_audio_path(runtime, request.audio_path) == audio.resolve()

    with pytest.raises(ASRInputError, match="outside managed runtime root"):
        validate_audio_path(runtime, tmp_path / "outside.wav")
    with pytest.raises(ASRInputError, match="absolute"):
        validate_audio_path(runtime, Path("relative.wav"))
    with pytest.raises(ASRInputError, match="does not exist"):
        validate_audio_path(runtime, runtime / "missing.wav")
    wrong_type = runtime / "media" / "audio" / "video.mp3"
    wrong_type.write_bytes(b"audio")
    with pytest.raises(ASRInputError, match="WAV"):
        validate_audio_path(runtime, wrong_type)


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
    assert result.language == "zh"
    assert result.model_name == "offline-test"


@pytest.mark.parametrize(
    "segment",
    [
        ASRSegmentData(-1, 10, "text", 0.5),
        ASRSegmentData(10, 10, "text", 0.5),
        ASRSegmentData(0, 10, "   ", 0.5),
        ASRSegmentData(0, 10, "text", -0.1),
        ASRSegmentData(0, 10, "text", 1.1),
        ASRSegmentData(0, 10, "text", float("nan")),
    ],
)
def test_invalid_segments_are_rejected(segment: ASRSegmentData) -> None:
    with pytest.raises(ASRResultError):
        normalize_segments([segment])


def test_empty_segments_and_model_name_are_rejected() -> None:
    with pytest.raises(ASRResultError, match="at least one"):
        normalize_segments([])
    with pytest.raises(ASRResultError, match="model name"):
        build_result(
            segments=[ASRSegmentData(0, 10, "text", None)],
            language=None,
            model_name=" ",
            mode=EngineMode.LOCAL,
            model_info={},
        )


def test_public_result_contract_rejects_inconsistent_or_non_json_data() -> None:
    segment = ASRSegmentData(0, 10, "真实分段", 0.9)
    inconsistent = ASRResult(
        segments=(segment,),
        full_text="伪造全文",
        language="zh",
        model_name="test",
        mode=EngineMode.LOCAL,
        model_info={},
    )
    with pytest.raises(ASRResultError, match="full text"):
        validate_result(inconsistent)

    invalid_info = ASRResult(
        segments=(segment,),
        full_text="真实分段",
        language="zh",
        model_name="test",
        mode=EngineMode.LOCAL,
        model_info={"nested": {"not": "a scalar"}},  # type: ignore[dict-item]
    )
    with pytest.raises(ASRResultError, match="model information"):
        validate_result(invalid_info)
