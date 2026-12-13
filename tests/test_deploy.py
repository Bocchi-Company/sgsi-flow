import os
import re
import shutil
import stat
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def deploy_dir(tmp_path):
    (tmp_path / 'scripts').mkdir()
    for name in ('iniciar_ubuntu.sh', 'scripts/chaves_env_faltantes.awk', '.env.example'):
        shutil.copy2(ROOT / name, tmp_path / name)
    return tmp_path


def run_deploy(directory, *args, **kwargs):
    return subprocess.run(['bash', str(directory / 'iniciar_ubuntu.sh'), *args],
                          cwd=directory, capture_output=True, text=True, timeout=15, **kwargs)


def test_sync_preserves_existing_values_and_adds_optional_keys_once(deploy_dir):
    env = deploy_dir / '.env'
    original = (
        b"\xef\xbb\xbfexport ADMIN_EMAIL = 'existente@example.invalid'\r\n"
        b"ADMIN_PASSWORD='credencial-ficticia'\n"
        b"OPENAI_API_KEY=\n"
        b"# ANTHROPIC_API_KEY=\n"
        b"COOKIE_SECURE=true\n"
        b"CUSTOM='valor em mais de uma linha\nAPP_PORT=9200\ntexto final'"
    )
    env.write_bytes(original)
    env.chmod(0o640)
    result = run_deploy(deploy_dir, '--sync-env')
    assert result.returncode == 0, result.stderr
    synced = env.read_bytes()
    assert synced.startswith(original + b'\n')
    assert b'\nAPP_PORT=8000\n' in synced
    assert b'\n# SGSI_IA_LOCAL_MODELO=\n' in synced
    for key in (b'ADMIN_EMAIL', b'ADMIN_PASSWORD', b'OPENAI_API_KEY', b'ANTHROPIC_API_KEY', b'COOKIE_SECURE'):
        assert synced.count(key) == 1
    assert stat.S_IMODE(env.stat().st_mode) == 0o640
    assert 'credencial-ficticia' not in result.stdout
    inode = env.stat().st_ino
    again = run_deploy(deploy_dir, '--sync-env')
    assert again.returncode == 0 and 'já estão sincronizadas' in again.stdout
    assert env.read_bytes() == synced and env.stat().st_ino == inode


def test_sync_handles_parallel_calls_and_keeps_the_existing_symlink(deploy_dir):
    real_env = deploy_dir / 'configuração privada'
    real_env.touch()
    env = deploy_dir / '.env'
    env.symlink_to(real_env.name)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run_deploy(deploy_dir, '--sync-env'), range(2)))

    assert all(result.returncode == 0 for result in results)
    assert env.is_symlink()
    content = real_env.read_text()
    assert content.count('APP_PORT=8000') == 1 and content.count('# SGSI_IA_LOCAL_MODELO=') == 1


def test_incomplete_quoted_value_leaves_the_env_intact(deploy_dir):
    env = deploy_dir / '.env'
    original = "SESSION_SECRET='valor iniciado\n"
    env.write_text(original)
    result = run_deploy(deploy_dir, '--sync-env')
    assert result.returncode != 0
    assert env.read_text() == original
    assert not list(deploy_dir.glob('.sgsi-env.*'))


def test_first_docker_deploy_syncs_before_starting_compose(deploy_dir):
    bin_dir = deploy_dir / 'bin'
    bin_dir.mkdir()
    docker = bin_dir / 'docker'
    docker.write_text(
        '#!/usr/bin/env bash\n'
        'case "$*" in\n'
        '  "compose version") exit 0;;\n'
        '  "compose up --build -d --wait --wait-timeout 90") test -f .env && awk \'/^APP_PORT=8000$/ { ok=1 } END { exit !ok }\' .env;;\n'
        '  "compose port web 8000") printf "127.0.0.1:8000\\n";;\n'
        '  *) exit 1;;\n'
        'esac\n'
    )
    docker.chmod(0o755)
    env_vars = {**os.environ, 'PATH': str(bin_dir) + os.pathsep + os.environ['PATH']}
    result = run_deploy(deploy_dir, input='deploy@example.invalid\n', env=env_vars)
    assert result.returncode == 0, result.stderr
    env = deploy_dir / '.env'
    content = env.read_text()
    assert re.search(r'^ADMIN_PASSWORD=[a-f0-9]{48}$', content, re.M)
    assert re.search(r'^SESSION_SECRET=[a-f0-9]{96}$', content, re.M)
    assert '# SGSI_IA_OPENAI_MODELO=' in content
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    redeploy = run_deploy(deploy_dir, env=env_vars)
    assert redeploy.returncode == 0
    assert 'Senha inicial:' not in redeploy.stdout
    assert env.read_text() == content
