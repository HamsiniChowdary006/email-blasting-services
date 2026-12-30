from pathlib import Path

from tools.checks.activation_gate import inspect_source


def test_missing_notice_gate_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "src/service/application/licensing.py"
    path.parent.mkdir(parents=True)
    path.write_text("issue licence when approved", encoding="utf-8")

    failures = inspect_source(path, tmp_path)

    assert any("activation.notice_issued" in failure for failure in failures)


def test_exact_status_leaking_to_user_serializer_is_rejected(
    tmp_path: Path,
) -> None:
    path = tmp_path / "src/service/web/serializers.py"
    path.parent.mkdir(parents=True)
    path.write_text('status = "Not Approved"', encoding="utf-8")

    failures = inspect_source(path, tmp_path)

    assert any("forbidden" in failure for failure in failures)
