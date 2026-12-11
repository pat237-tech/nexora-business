"""Série 9 — sauvegarde et restauration (réplication, sauvegardes indépendantes, PITR).

Le scénario complet est un script shell qui crée ses propres serveurs PostgreSQL
temporaires : infra/backup/scenario-pitr.sh. Ce test le lance lorsque
NEXORA_RUN_BACKUP_SCENARIO=1 (il dure environ 3 minutes).
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "infra" / "backup" / "scenario-pitr.sh"


@pytest.mark.backup
@pytest.mark.skipif(
    os.environ.get("NEXORA_RUN_BACKUP_SCENARIO") != "1", reason="scénario long : NEXORA_RUN_BACKUP_SCENARIO=1"
)
@pytest.mark.skipif(shutil.which("pgbackrest") is None, reason="pgBackRest absent")
def test_backup_scenario_is_conform():
    cmd = ["bash", str(SCRIPT)]
    if os.geteuid() == 0:
        cmd = ["su", "postgres", "-c", f"bash {SCRIPT}"]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
    assert "Résultat global : CONFORME" in result.stdout


def test_scenario_script_is_present_and_executable():
    assert SCRIPT.exists() and os.access(SCRIPT, os.X_OK)
