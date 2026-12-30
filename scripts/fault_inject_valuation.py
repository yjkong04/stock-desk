"""Deterministic fault injection for desk/valuation.py.

Applies a fixed set of realistic financial-logic mutations to an isolated
temporary copy of the desk package (the working tree is never modified), runs
the valuation pytest suite against each mutant, and reports KILLED / SURVIVED.

Exit codes:
  0 — baseline green and every mutant was killed
  1 — at least one mutant survived, or baseline/collection failed (fail-closed)
  2 — usage / environment error (e.g. target file missing, mutant snippet not unique)
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "desk" / "valuation.py"
TEST_SELECTOR = "tests/test_valuation.py"
DEFAULT_TIMEOUT_S = 90


@dataclass(frozen=True)
class Mutant:
    """One deterministic source mutation with a unique `old` snippet."""

    id: str
    description: str
    old: str
    new: str


# Focused financial-logic faults: flipped guards/signs, wrong denominators,
# dropped period alignment, inverted ratios, and broken YoY lookback. Each
# `old` must appear exactly once in desk/valuation.py.
MUTANTS: tuple[Mutant, ...] = (
    Mutant(
        id="growth_sign_flip",
        description="YoY growth subtracts latest from prior (sign flipped)",
        old="(latest_value - prior_value) / abs(prior_value)",
        new="(prior_value - latest_value) / abs(prior_value)",
    ),
    Mutant(
        id="growth_drop_abs_base",
        description="YoY growth divides by signed prior instead of abs(prior)",
        old="(latest_value - prior_value) / abs(prior_value)",
        new="(latest_value - prior_value) / prior_value",
    ),
    Mutant(
        id="growth_drop_zero_prior_guard",
        description="YoY growth no longer skips a zero prior-period base",
        old="if not isinstance(prior_value, (int, float)) or isinstance(prior_value, bool) or prior_value == 0:",
        new="if not isinstance(prior_value, (int, float)) or isinstance(prior_value, bool):",
    ),
    Mutant(
        id="growth_wrong_lookback_days",
        description="YoY lookback uses ~one quarter instead of one year",
        old="prior = _nearest_period(periods[:-1], latest_end - timedelta(days=365))",
        new="prior = _nearest_period(periods[:-1], latest_end - timedelta(days=90))",
    ),
    Mutant(
        id="growth_pick_farthest_prior",
        description="Nearest-period helper prefers the farther match within tolerance",
        old="if diff <= tolerance_days and (best_diff is None or diff < best_diff):",
        new="if diff <= tolerance_days and (best_diff is None or diff > best_diff):",
    ),
    Mutant(
        id="price_to_sales_use_quarter_revenue",
        description="Price/Sales divides by latest-quarter revenue instead of trailing year",
        old='"value": round(market_cap / revenue_year, 4),\n            "label": "Price/Sales",',
        new='"value": round(market_cap / revenue, 4),\n            "label": "Price/Sales",',
    ),
    Mutant(
        id="price_to_sales_allow_zero_revenue",
        description="Price/Sales allows a zero trailing-year revenue denominator",
        old="if (market_cap is not None and market_cap > 0 and revenue_year is not None and revenue_year > 0\n"
            "            and _inputs_fresh(today, trailing_year.get(\"revenue\"))):",
        new="if (market_cap is not None and market_cap > 0 and revenue_year is not None and revenue_year >= 0\n"
            "            and _inputs_fresh(today, trailing_year.get(\"revenue\"))):",
    ),
    Mutant(
        id="net_margin_drop_period_end_align",
        description="Net margin ignores mismatched period_end between revenue and net income",
        old="and _period_end(fundamentals, \"revenue\") == _period_end(fundamentals, \"net_income\")\n"
            "            and _start(fundamentals, \"revenue\") == _start(fundamentals, \"net_income\")\n"
            "            and _inputs_fresh(today, fundamentals.get(\"revenue\"), fundamentals.get(\"net_income\"))):",
        new="and _start(fundamentals, \"revenue\") == _start(fundamentals, \"net_income\")\n"
            "            and _inputs_fresh(today, fundamentals.get(\"revenue\"), fundamentals.get(\"net_income\"))):",
    ),
    Mutant(
        id="net_margin_drop_start_align",
        description="Net margin ignores mismatched start between revenue and net income",
        old="and _period_end(fundamentals, \"revenue\") == _period_end(fundamentals, \"net_income\")\n"
            "            and _start(fundamentals, \"revenue\") == _start(fundamentals, \"net_income\")\n"
            "            and _inputs_fresh(today, fundamentals.get(\"revenue\"), fundamentals.get(\"net_income\"))):",
        new="and _period_end(fundamentals, \"revenue\") == _period_end(fundamentals, \"net_income\")\n"
            "            and _inputs_fresh(today, fundamentals.get(\"revenue\"), fundamentals.get(\"net_income\"))):",
    ),
    Mutant(
        id="cash_to_debt_allow_zero_debt",
        description="Cash-to-debt allows a zero long-term-debt denominator",
        old="if (cash is not None and long_term_debt is not None and long_term_debt > 0\n"
            "            and _inputs_fresh(today, fundamentals.get(\"cash\"), fundamentals.get(\"long_term_debt\"))):",
        new="if (cash is not None and long_term_debt is not None and long_term_debt >= 0\n"
            "            and _inputs_fresh(today, fundamentals.get(\"cash\"), fundamentals.get(\"long_term_debt\"))):",
    ),
    Mutant(
        id="cash_to_debt_inverted",
        description="Cash-to-debt inverts the ratio (debt/cash instead of cash/debt)",
        old='"value": round(cash / long_term_debt, 4),\n            "label": "Cash-to-debt",',
        new='"value": round(long_term_debt / cash, 4),\n            "label": "Cash-to-debt",',
    ),
    Mutant(
        id="liabilities_to_assets_inverted",
        description="Liabilities/assets inverts the ratio",
        old='"value": round(total_liabilities / total_assets, 4),\n            "label": "Liabilities/assets",',
        new='"value": round(total_assets / total_liabilities, 4),\n            "label": "Liabilities/assets",',
    ),
    Mutant(
        id="liabilities_to_assets_allow_zero_assets",
        description="Liabilities/assets allows a zero total-assets denominator",
        old="if (total_liabilities is not None and total_assets is not None and total_assets > 0\n"
            "            and _inputs_fresh(today, fundamentals.get(\"total_liabilities\"), fundamentals.get(\"total_assets\"))):",
        new="if (total_liabilities is not None and total_assets is not None and total_assets >= 0\n"
            "            and _inputs_fresh(today, fundamentals.get(\"total_liabilities\"), fundamentals.get(\"total_assets\"))):",
    ),
    Mutant(
        id="price_to_earnings_allow_non_positive",
        description="P/E is computed for zero/negative trailing net income",
        old="if (market_cap is not None and market_cap > 0 and net_income_year is not None and net_income_year > 0\n"
            "            and _inputs_fresh(today, trailing_year.get(\"net_income\"))):",
        new="if (market_cap is not None and market_cap > 0 and net_income_year is not None and net_income_year != 0\n"
            "            and _inputs_fresh(today, trailing_year.get(\"net_income\"))):",
    ),
    Mutant(
        id="price_to_book_allow_zero_equity",
        description="P/B allows a zero stockholders-equity denominator",
        old="if (market_cap is not None and market_cap > 0 and stockholders_equity is not None and stockholders_equity > 0\n"
            "            and _inputs_fresh(today, fundamentals.get(\"stockholders_equity\"))):",
        new="if (market_cap is not None and market_cap > 0 and stockholders_equity is not None and stockholders_equity >= 0\n"
            "            and _inputs_fresh(today, fundamentals.get(\"stockholders_equity\"))):",
    ),
    Mutant(
        id="price_to_book_allow_negative_equity",
        description="P/B allows a negative stockholders-equity denominator (!= 0 instead of > 0)",
        old="if (market_cap is not None and market_cap > 0 and stockholders_equity is not None and stockholders_equity > 0\n"
            "            and _inputs_fresh(today, fundamentals.get(\"stockholders_equity\"))):",
        new="if (market_cap is not None and market_cap > 0 and stockholders_equity is not None and stockholders_equity != 0\n"
            "            and _inputs_fresh(today, fundamentals.get(\"stockholders_equity\"))):",
    ),
    Mutant(
        id="free_cash_flow_add_capex",
        description="Free cash flow adds capex instead of subtracting it",
        old="free_cash_flow = cash_flow_year - capex_year",
        new="free_cash_flow = cash_flow_year + capex_year",
    ),
    Mutant(
        id="free_cash_flow_allow_non_positive",
        description="P/FCF is reported when free cash flow is negative",
        old="if free_cash_flow > 0:",
        new="if free_cash_flow != 0:",
    ),
    Mutant(
        id="ocf_margin_drop_period_align",
        description="Operating cash flow margin ignores mismatched trailing-year period ends",
        old="if (revenue_year is not None and revenue_year > 0 and cash_flow_year is not None\n"
            "            and _period_end(trailing_year, \"operating_cash_flow\") == _period_end(trailing_year, \"revenue\")\n"
            "            and _inputs_fresh(today, trailing_year.get(\"operating_cash_flow\"), trailing_year.get(\"revenue\"))):",
        new="if (revenue_year is not None and revenue_year > 0 and cash_flow_year is not None\n"
            "            and _inputs_fresh(today, trailing_year.get(\"operating_cash_flow\"), trailing_year.get(\"revenue\"))):",
    ),
    Mutant(
        id="fcf_drop_period_align",
        description="P/FCF ignores mismatched OCF vs capex period ends",
        old="and _period_end(trailing_year, \"operating_cash_flow\")\n"
            "            == _period_end(trailing_year, \"capital_expenditures\")\n"
            "            and _inputs_fresh(today, trailing_year.get(\"operating_cash_flow\"),\n"
            "                              trailing_year.get(\"capital_expenditures\"))):",
        new="and _inputs_fresh(today, trailing_year.get(\"operating_cash_flow\"),\n"
            "                              trailing_year.get(\"capital_expenditures\"))):",
    ),
)


@dataclass(frozen=True)
class MutantResult:
    mutant: Mutant
    status: str  # KILLED | SURVIVED | ERROR
    detail: str
    duration_s: float


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def apply_mutant(source: str, mutant: Mutant) -> str:
    """Return source with exactly one replacement; raise if the snippet is not unique."""
    count = source.count(mutant.old)
    if count != 1:
        raise ValueError(
            f"mutant {mutant.id!r}: expected exactly 1 occurrence of snippet, found {count}"
        )
    return source.replace(mutant.old, mutant.new, 1)


def validate_mutants(source: str, mutants: tuple[Mutant, ...] = MUTANTS) -> None:
    """Fail fast if any mutant cannot be applied cleanly to the given source."""
    for mutant in mutants:
        apply_mutant(source, mutant)


def _pytest_command(test_selector: str, *, project: Path) -> list[str]:
    # --project keeps the real uv env; cwd is the isolated tree so `import desk`
    # cannot resolve to the working-tree package (sys.path[0] / pythonpath=. ).
    return [
        "uv",
        "run",
        "--no-sync",
        "--project",
        str(project),
        "pytest",
        test_selector,
        "-q",
        "--tb=line",
        "-o",
        "pythonpath=.",
    ]


def run_pytest(
    *,
    isolated_root: Path,
    test_selector: str = TEST_SELECTOR,
    timeout_s: float,
    project: Path,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    # Drop any ambient PYTHONPATH so the isolated tree wins unambiguously.
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        _pytest_command(test_selector, project=project),
        cwd=isolated_root,
        env=env,
        text=True,
        capture_output=True,
        timeout=timeout_s,
    )


_PASSED_RE = re.compile(r"(\d+)\s+passed")
_COLLECTED_RE = re.compile(r"collected\s+(\d+)\s+item")


def pytest_collected_count(output: str) -> int | None:
    """Best-effort parse of how many tests pytest collected/ran."""
    m = _COLLECTED_RE.search(output)
    if m:
        return int(m.group(1))
    m = _PASSED_RE.search(output)
    if m:
        return int(m.group(1))
    if "no tests ran" in output or "collected 0 items" in output:
        return 0
    return None


def is_baseline_acceptable(result: subprocess.CompletedProcess[str]) -> tuple[bool, str]:
    """Fail-closed: baseline must exit 0 and collect/run at least one test."""
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0:
        return False, f"baseline pytest failed (exit {result.returncode})"
    count = pytest_collected_count(output)
    if count is None:
        return False, "baseline pytest output did not report a test count"
    if count == 0:
        return False, "baseline pytest collected/ran 0 tests"
    return True, f"baseline ok ({count} tests)"


def mutant_status_from_pytest(result: subprocess.CompletedProcess[str]) -> tuple[str, str]:
    """Map a mutant pytest run to KILLED / SURVIVED."""
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode == 0:
        count = pytest_collected_count(output)
        if count == 0:
            # A silent green with zero tests would hide survivors — treat as error-like survive.
            return "SURVIVED", "pytest collected/ran 0 tests under mutant"
        return "SURVIVED", f"pytest still passed ({count} tests)"
    return "KILLED", f"pytest failed (exit {result.returncode})"


def prepare_isolated_workspace(source: str, dest_parent: Path, *, project: Path = ROOT) -> Path:
    """Build an isolated tree with desk/ + valuation tests; overwrite valuation.py."""
    desk_src = project / "desk"
    desk_dst = dest_parent / "desk"
    shutil.copytree(
        desk_src,
        desk_dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )
    (desk_dst / "valuation.py").write_text(source, encoding="utf-8")

    tests_dst = dest_parent / "tests"
    tests_dst.mkdir(parents=True, exist_ok=True)
    for name in ("conftest.py", "test_valuation.py"):
        shutil.copy2(project / "tests" / name, tests_dst / name)
    return dest_parent


def evaluate_mutant(
    mutant: Mutant,
    original_source: str,
    *,
    timeout_s: float,
    project: Path,
) -> MutantResult:
    started = time.perf_counter()
    try:
        mutated = apply_mutant(original_source, mutant)
    except ValueError as exc:
        return MutantResult(mutant, "ERROR", str(exc), time.perf_counter() - started)

    work = Path(tempfile.mkdtemp(prefix=f"fault-inject-{mutant.id}-"))
    try:
        prepare_isolated_workspace(mutated, work, project=project)
        try:
            result = run_pytest(
                isolated_root=work,
                timeout_s=timeout_s,
                project=project,
            )
        except subprocess.TimeoutExpired:
            return MutantResult(
                mutant,
                "KILLED",
                f"pytest timed out after {timeout_s:.0f}s",
                time.perf_counter() - started,
            )
        status, detail = mutant_status_from_pytest(result)
        return MutantResult(mutant, status, detail, time.perf_counter() - started)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_campaign(
    *,
    mutants: tuple[Mutant, ...] = MUTANTS,
    target: Path = TARGET,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    project: Path | None = None,
) -> tuple[list[MutantResult], str]:
    """Run baseline then each mutant. Returns (results, baseline_message).

    Raises RuntimeError on fail-closed baseline / validation problems.
    """
    project = project or ROOT
    target = target if target.is_absolute() else project / target
    if not target.is_file():
        raise RuntimeError(f"target not found: {target}")
    test_file = project / TEST_SELECTOR
    if not test_file.is_file():
        raise RuntimeError(f"test file not found: {test_file}")

    original = target.read_text(encoding="utf-8")
    before_hash = sha256_file(target)
    validate_mutants(original, mutants)

    baseline_work = Path(tempfile.mkdtemp(prefix="fault-inject-baseline-"))
    try:
        prepare_isolated_workspace(original, baseline_work, project=project)
        baseline = run_pytest(
            isolated_root=baseline_work,
            timeout_s=timeout_s,
            project=project,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"baseline pytest timed out after {timeout_s:.0f}s") from exc
    finally:
        shutil.rmtree(baseline_work, ignore_errors=True)

    ok, baseline_msg = is_baseline_acceptable(baseline)
    if not ok:
        output = (baseline.stdout or "") + (baseline.stderr or "")
        raise RuntimeError(f"{baseline_msg}\n{output.strip()}")

    results = [
        evaluate_mutant(
            mutant,
            original,
            timeout_s=timeout_s,
            project=project,
        )
        for mutant in mutants
    ]

    after_hash = sha256_file(target)
    if after_hash != before_hash:
        raise RuntimeError(
            "working tree target changed during fault injection — refusing to trust results"
        )
    return results, baseline_msg


def format_report(results: list[MutantResult], *, baseline_msg: str, elapsed_s: float) -> str:
    lines = [
        "Fault injection: desk/valuation.py",
        f"Baseline: {baseline_msg}",
        "",
    ]
    killed = survived = errors = 0
    for r in results:
        lines.append(f"  {r.status:<8} {r.mutant.id} — {r.mutant.description} ({r.detail}; {r.duration_s:.1f}s)")
        if r.status == "KILLED":
            killed += 1
        elif r.status == "SURVIVED":
            survived += 1
        else:
            errors += 1
    total = len(results)
    lines.append("")
    lines.append(
        f"Summary: {killed}/{total} killed, {survived} survived, {errors} errors "
        f"in {elapsed_s:.1f}s"
    )
    if survived or errors:
        lines.append("FAIL: fault injection is fail-closed when any mutant survives or errors.")
    else:
        lines.append("PASS: every mutant was killed.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_S,
        help=f"per-mutant pytest timeout in seconds (default {DEFAULT_TIMEOUT_S})",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="print mutant ids and descriptions, then exit",
    )
    args = parser.parse_args(argv)

    if args.list:
        for mutant in MUTANTS:
            print(f"{mutant.id}: {mutant.description}")
        return 0

    started = time.perf_counter()
    before_hash = sha256_file(TARGET) if TARGET.is_file() else None
    try:
        results, baseline_msg = run_campaign(timeout_s=args.timeout)
    except RuntimeError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        if before_hash is not None and TARGET.is_file() and sha256_file(TARGET) != before_hash:
            print("ERROR: desk/valuation.py was modified; restore it before continuing.", file=sys.stderr)
        return 1

    elapsed = time.perf_counter() - started
    report = format_report(results, baseline_msg=baseline_msg, elapsed_s=elapsed)
    print(report)

    if before_hash is not None and sha256_file(TARGET) != before_hash:
        print("ERROR: desk/valuation.py was modified during the run.", file=sys.stderr)
        return 1

    if any(r.status != "KILLED" for r in results):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
