from pathlib import Path

import pytest
from app.db.types import Platform
from app.media.cache import MediaCache
from app.media.ffmpeg import FfmpegProcessor
from app.media.process import ProcessRunner

FFMPEG = Path(r"D:\zhinengyuyin\ffmpeg-8.0.1-essentials_build\bin\ffmpeg.exe")
FFPROBE = Path(r"D:\zhinengyuyin\ffmpeg-8.0.1-essentials_build\bin\ffprobe.exe")


@pytest.mark.skipif(not (FFMPEG.is_file() and FFPROBE.is_file()), reason="external FFmpeg absent")
def test_existing_ffmpeg_produces_real_16khz_mono_audio(tmp_path: Path) -> None:
    cache = MediaCache(tmp_path / ".runtime")
    source = cache.video_path(Platform.BILIBILI, "BV1ffmpegTest", "mp4")
    source.parent.mkdir(parents=True)
    runner = ProcessRunner()
    runner.run(
        [
            str(FFMPEG),
            "-hide_banner",
            "-nostdin",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=320x180:d=1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=44100:duration=1",
            "-shortest",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            str(source),
        ],
        stage="generate synthetic media",
    )

    artifact = FfmpegProcessor(FFMPEG, FFPROBE, cache, runner).extract_audio(
        Platform.BILIBILI, "BV1ffmpegTest", source
    )

    probe = runner.run(
        [
            str(FFPROBE),
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=sample_rate,channels,codec_name",
            "-of",
            "json",
            str(artifact.path),
        ],
        stage="verify synthetic audio",
    )
    assert '"sample_rate": "16000"' in probe.stdout
    assert '"channels": 1' in probe.stdout
    assert '"codec_name": "pcm_s16le"' in probe.stdout
