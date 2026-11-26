"""The autouse fixture in conftest.py keeps every test away from real data folders."""
from pathlib import Path

from desk import config


def test_every_test_uses_temporary_paths(tmp_path):
    real_fidelity = Path.home() / "Documents" / "Finance"
    assert real_fidelity not in config.FIDELITY_DIR.parents and not config.FIDELITY_DIR.exists()
    for p in (config.DATA_DIR, config.DB_PATH, config.RAW_DIR, config.LOCK_PATH, config.EXPENSE_RATIOS_PATH):
        assert config.ROOT / "data" not in [p, *p.parents]
        assert tmp_path.parent in p.parents
