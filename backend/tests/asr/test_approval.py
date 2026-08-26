import pytest
from app.asr.approval import UploadApprovalGate
from app.asr.errors import UploadApprovalError


def issue(gate: UploadApprovalGate, *, approved: bool = True) -> str:
    return gate.issue(
        task_id=4,
        audio_checksum="abc",
        base_url="https://ASR.Example.test/v1/",
        model_name="whisper-1",
        approved=approved,
    )


def consume(gate: UploadApprovalGate, approval_id: str, **changes: object) -> None:
    values: dict[str, object] = {
        "task_id": 4,
        "audio_checksum": "abc",
        "base_url": "https://asr.example.test/v1",
        "model_name": "whisper-1",
        "upload_type": "audio",
    }
    values.update(changes)
    gate.consume(approval_id, **values)  # type: ignore[arg-type]


def test_approval_is_normalized_bound_and_single_use() -> None:
    gate = UploadApprovalGate()
    approval_id = issue(gate)

    consume(gate, approval_id)

    with pytest.raises(UploadApprovalError, match="invalid or already consumed"):
        consume(gate, approval_id)


@pytest.mark.parametrize(
    ("field", "wrong_value"),
    [
        ("task_id", 9),
        ("audio_checksum", "different"),
        ("base_url", "https://other.example.test/v1"),
        ("model_name", "other-model"),
        ("upload_type", "text"),
    ],
)
def test_mismatched_approval_is_rejected_and_invalidated(field: str, wrong_value: object) -> None:
    gate = UploadApprovalGate()
    approval_id = issue(gate)

    with pytest.raises(UploadApprovalError, match="does not match"):
        consume(gate, approval_id, **{field: wrong_value})
    with pytest.raises(UploadApprovalError, match="invalid or already consumed"):
        consume(gate, approval_id)


def test_rejected_approval_is_never_issued() -> None:
    with pytest.raises(UploadApprovalError, match="not approved"):
        issue(UploadApprovalGate(), approved=False)
