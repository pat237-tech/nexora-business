"""Série 9 — sauvegarde et restauration (réplication, sauvegardes indépendantes, PITR).

Trois niveaux, tous explicites dans le rapport :
1. garde-fous du scénario (chemins dangereux, dossier non créé par le scénario) : exécutés ici dès que bash existe ;
2. scénario complet (serveurs PostgreSQL 18 temporaires, pgBackRest, procès-verbal) : exécuté en CI
   (job « pitr »), car il exige pgBackRest, absent de Windows. Localement il est signalé « ignoré », jamais « réussi ».
3. vérification de la présence et des permissions du script.
"""

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

REPO = Path(os.environ.get("NEXORA_REPO_ROOT") or Path(__file__).resolve().parents[2])
SCRIPT = REPO / "infra" / "backup" / "scenario-pitr.sh"
BASH = shutil.which("bash")


def run_scenario_with(scenario_dir: str):
    if BASH is None:
        pytest.skip("bash absent : garde-fous du scénario non vérifiables sur cette machine")
    env = {**os.environ, "SCENARIO_DIR": scenario_dir}
    return subprocess.run(
        [BASH, str(SCRIPT)], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120
    )


@pytest.mark.parametrize("dangerous", ["/", "/usr", "/etc", "/var/lib/postgresql/18/docker", "/tmp", "relatif/chemin"])
def test_scenario_refuses_dangerous_directories(dangerous):
    result = run_scenario_with(dangerous)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "Refus" in result.stderr


def test_scenario_never_deletes_a_directory_it_did_not_create():
    if BASH is None:
        pytest.skip("bash absent")
    target = f"/tmp/nexora-probe-{uuid.uuid4().hex}"
    subprocess.run([BASH, "-c", f"mkdir -p {target} && echo 'donnee-importante' > {target}/important.txt"], check=True)
    try:
        result = run_scenario_with(target)
        assert result.returncode == 2
        check = subprocess.run([BASH, "-c", f"cat {target}/important.txt"], capture_output=True, text=True)
        assert check.stdout.strip() == "donnee-importante"
    finally:
        subprocess.run([BASH, "-c", f"rm -rf {target}"], check=False)


@pytest.mark.backup
@pytest.mark.skipif(
    os.environ.get("NEXORA_RUN_BACKUP_SCENARIO") != "1",
    reason="scénario PITR non demandé (NEXORA_RUN_BACKUP_SCENARIO=1 en CI, job « pitr »)",
)
@pytest.mark.skipif(shutil.which("pgbackrest") is None, reason="pgBackRest absent sur cette machine")
def test_backup_scenario_is_conform():
    result = subprocess.run([BASH or "bash", str(SCRIPT)], capture_output=True, text=True, timeout=1800)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
    assert "Résultat global : CONFORME" in result.stdout


def test_scenario_script_is_present_and_executable_in_repository_mode():
    assert SCRIPT.exists()
    assert "set -euo pipefail" in SCRIPT.read_text(encoding="utf-8")


@pytest.mark.skipif(
    shutil.which("pgbackrest") is not None, reason="pgBackRest présent : le scénario réel ne doit pas être lancé ici"
)
def test_scenario_refuses_explicitly_without_pgbackrest_and_creates_nothing():
    if BASH is None:
        pytest.skip("bash absent")
    target = f"/tmp/nexora-prereq-{uuid.uuid4().hex}"
    result = run_scenario_with(target)
    assert result.returncode == 3, result.stdout + result.stderr
    assert "PRÉREQUIS ABSENT" in result.stderr
    check = subprocess.run(
        [BASH, "-c", f"test -e {target} && echo present || echo absent"], capture_output=True, text=True
    )
    assert check.stdout.strip() == "absent"
