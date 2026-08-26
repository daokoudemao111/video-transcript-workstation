import json
from pathlib import Path

import pytest
from app.engine_config import EngineRuntimeConfig


def test_engine_config_parses_independent_api_and_local_modes(tmp_path: Path) -> None:
    config = EngineRuntimeConfig.from_json(
        json.dumps(
            {
                "asr": {
                    "mode": "api",
                    "base_url": "https://api.example/v1",
                    "model": "whisper-1",
                    "allow_upload": True,
                },
                "llm": {"mode": "local"},
            }
        ),
        asr_api_key="secret",
        llm_api_key=None,
    )

    assert config.asr.mode == "api"
    assert config.asr.provider == "openai_compatible"
    assert config.asr.api_key is not None
    assert config.asr.allow_upload is True
    assert config.llm.mode == "local"
    assert "secret" not in repr(config)


def test_engine_config_parses_volcengine_asr() -> None:
    config = EngineRuntimeConfig.from_json(
        json.dumps(
            {
                "asr": {
                    "mode": "api",
                    "provider": "volcengine",
                    "app_id": "5722013751",
                    "resource_id": "volc.seedasr.auc",
                    "allow_upload": True,
                },
                "llm": {"mode": "local"},
            }
        ),
        asr_api_key="access-token",
        llm_api_key=None,
    )

    assert config.asr.provider == "volcengine"
    assert config.asr.app_id == "5722013751"
    assert config.asr.resource_id == "volc.seedasr.auc"
    assert config.asr.api_key is not None
    assert config.asr.api_key.get_secret_value() == "access-token"
    assert "access-token" not in repr(config)


def test_remote_engine_requires_https_except_for_loopback() -> None:
    payload = json.dumps(
        {
            "asr": {
                "mode": "api",
                "base_url": "http://remote.example/v1",
                "model": "whisper-1",
                "allow_upload": True,
            },
            "llm": {"mode": "local"},
        }
    )

    with pytest.raises(ValueError, match="HTTPS"):
        EngineRuntimeConfig.from_json(payload, asr_api_key="secret", llm_api_key=None)
