from pathlib import Path
import tempfile

from scripts.quality_gate import find_violations


def test_kod_kraver_tester_och_dokumentation():
    errors = find_violations({"schemamotor/build.py"})
    assert len(errors) == 2
    assert find_violations({"schemamotor/build.py", "docs/regler.md", "tests/test_motor.py"}) == []


def test_ocksa_ai_adapter_kraver_tester():
    errors = find_violations({"dodexai/budget.py"})
    assert any("teständring" in e for e in errors)


def test_validate_får_inte_importera_schemamotor():
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "schemamotor"
        path.mkdir()
        (path / "validate.py").write_text("from schemamotor.build import los\n", encoding="utf-8")
        issues = find_violations(set(), root=Path(d))
        assert any("får inte importera" in e for e in issues)
        (path / "validate.py").write_text("from datetime import date\n", encoding="utf-8")
        assert find_violations(set(), root=Path(d)) == []
