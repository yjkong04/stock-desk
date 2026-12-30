"""Unit tests for scripts/fault_inject_valuation.py.

These cover the runner's fail-closed behaviour and the guarantee that the
working-tree valuation module is never mutated — not the financial mutants
themselves (those are exercised by running the script end-to-end).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts import fault_inject_valuation as fi


def _completed(code: int, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["pytest"], returncode=code, stdout=stdout, stderr=stderr)


def test_every_mutant_snippet_applies_exactly_once_to_real_source():
    source = fi.TARGET.read_text(encoding="utf-8")
    fi.validate_mutants(source, fi.MUTANTS)
    for mutant in fi.MUTANTS:
        mutated = fi.apply_mutant(source, mutant)
        assert mutated != source
        assert mutant.new in mutated


def test_apply_mutant_rejects_non_unique_snippet():
    mutant = fi.Mutant("dup", "x", old="aa", new="bb")
    with pytest.raises(ValueError, match="exactly 1 occurrence"):
        fi.apply_mutant("aa aa", mutant)
    with pytest.raises(ValueError, match="exactly 1 occurrence"):
        fi.apply_mutant("zz", mutant)


def test_baseline_fail_closed_on_pytest_failure():
    ok, msg = fi.is_baseline_acceptable(_completed(1, "1 failed"))
    assert ok is False
    assert "failed" in msg


def test_baseline_fail_closed_on_zero_tests():
    ok, msg = fi.is_baseline_acceptable(_completed(0, "collected 0 items\n"))
    assert ok is False
    assert "0 tests" in msg


def test_baseline_accepts_green_suite_with_passes():
    ok, msg = fi.is_baseline_acceptable(_completed(0, "26 passed in 0.1s\n"))
    assert ok is True
    assert "26" in msg


def test_mutant_survived_when_pytest_still_passes():
    status, detail = fi.mutant_status_from_pytest(_completed(0, "26 passed in 0.1s\n"))
    assert status == "SURVIVED"
    assert "passed" in detail


def test_mutant_killed_when_pytest_fails():
    status, detail = fi.mutant_status_from_pytest(_completed(1, "1 failed, 25 passed\n"))
    assert status == "KILLED"
    assert "exit 1" in detail


def test_run_campaign_fails_closed_when_mutant_survives(monkeypatch, tmp_path):
    """A green mutant pytest run must surface as SURVIVED and keep the tree clean."""
    project = tmp_path / "proj"
    desk = project / "desk"
    tests = project / "tests"
    desk.mkdir(parents=True)
    tests.mkdir()
    target = desk / "valuation.py"
    # Tiny stand-in source with one replaceable snippet.
    target.write_text("VALUE = 1\n", encoding="utf-8")
    (desk / "__init__.py").write_text("", encoding="utf-8")
    (tests / "conftest.py").write_text("# empty\n", encoding="utf-8")
    (tests / "test_valuation.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    mutant = fi.Mutant(
        id="flip_value",
        description="VALUE flipped to 0",
        old="VALUE = 1",
        new="VALUE = 0",
    )
    before = fi.sha256_file(target)

    def fake_pytest(*, isolated_root, test_selector=fi.TEST_SELECTOR, timeout_s, project):
        # Always green — baseline ok, mutant "survives".
        return _completed(0, "1 passed in 0.01s\n")

    monkeypatch.setattr(fi, "run_pytest", fake_pytest)
    # Avoid copying the real desk package; point prepare at our tiny tree.
    monkeypatch.setattr(fi, "ROOT", project)

    results, baseline_msg = fi.run_campaign(
        mutants=(mutant,),
        target=target,
        timeout_s=5,
        project=project,
    )
    assert "1 tests" in baseline_msg or "ok" in baseline_msg
    assert len(results) == 1
    assert results[0].status == "SURVIVED"
    assert fi.sha256_file(target) == before
    assert target.read_text(encoding="utf-8") == "VALUE = 1\n"

    report = fi.format_report(results, baseline_msg=baseline_msg, elapsed_s=0.1)
    assert "SURVIVED" in report
    assert "FAIL" in report


def test_run_campaign_raises_when_baseline_fails(monkeypatch, tmp_path):
    project = tmp_path / "proj"
    desk = project / "desk"
    tests = project / "tests"
    desk.mkdir(parents=True)
    tests.mkdir()
    target = desk / "valuation.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")
    (desk / "__init__.py").write_text("", encoding="utf-8")
    (tests / "conftest.py").write_text("# empty\n", encoding="utf-8")
    (tests / "test_valuation.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    mutant = fi.Mutant("flip", "x", old="VALUE = 1", new="VALUE = 0")
    before = fi.sha256_file(target)

    def fake_pytest(*, isolated_root, test_selector=fi.TEST_SELECTOR, timeout_s, project):
        return _completed(1, "1 failed\n")

    monkeypatch.setattr(fi, "run_pytest", fake_pytest)
    monkeypatch.setattr(fi, "ROOT", project)

    with pytest.raises(RuntimeError, match="baseline"):
        fi.run_campaign(mutants=(mutant,), target=target, timeout_s=5, project=project)
    assert fi.sha256_file(target) == before


def test_main_returns_nonzero_when_campaign_reports_survivor(monkeypatch, tmp_path):
    target = tmp_path / "valuation.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")
    monkeypatch.setattr(fi, "TARGET", target)
    monkeypatch.setattr(fi, "sha256_file", lambda path: "abc")

    survivor = fi.MutantResult(
        mutant=fi.Mutant("x", "desc", "a", "b"),
        status="SURVIVED",
        detail="still passed",
        duration_s=0.1,
    )

    def fake_campaign(**kwargs):
        return [survivor], "baseline ok (1 tests)"

    monkeypatch.setattr(fi, "run_campaign", fake_campaign)
    assert fi.main([]) == 1


def test_main_returns_zero_when_all_killed(monkeypatch, tmp_path):
    target = tmp_path / "valuation.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")
    monkeypatch.setattr(fi, "TARGET", target)
    monkeypatch.setattr(fi, "sha256_file", lambda path: "abc")

    killed = fi.MutantResult(
        mutant=fi.Mutant("x", "desc", "a", "b"),
        status="KILLED",
        detail="pytest failed",
        duration_s=0.1,
    )

    def fake_campaign(**kwargs):
        return [killed], "baseline ok (1 tests)"

    monkeypatch.setattr(fi, "run_campaign", fake_campaign)
    assert fi.main([]) == 0


def test_prepare_isolated_workspace_does_not_touch_project_valuation(tmp_path):
    project = tmp_path / "proj"
    desk = project / "desk"
    tests = project / "tests"
    desk.mkdir(parents=True)
    tests.mkdir()
    original = "ORIGINAL = True\n"
    (desk / "valuation.py").write_text(original, encoding="utf-8")
    (desk / "__init__.py").write_text("", encoding="utf-8")
    (tests / "conftest.py").write_text("#\n", encoding="utf-8")
    (tests / "test_valuation.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    work = tmp_path / "work"
    work.mkdir()
    fi.prepare_isolated_workspace("MUTATED = True\n", work, project=project)

    assert (desk / "valuation.py").read_text(encoding="utf-8") == original
    assert (work / "desk" / "valuation.py").read_text(encoding="utf-8") == "MUTATED = True\n"
    assert (work / "tests" / "test_valuation.py").is_file()
