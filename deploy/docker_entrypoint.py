"""Pure-Python container entrypoint for TreeHoster Docker deployments.

Builds the configured deployment automatically on first boot if the SQLite database
does not exist yet and `TREEHOSTER_AUTO_BUILD=1`, then execs Gunicorn.
"""

import os
from pathlib import Path
import subprocess
import sys


BASE_DIR = Path(__file__).resolve().parent.parent


def _env_truthy(key: str, default: str = '0') -> bool:
    return os.environ.get(key, default).strip().lower() in ('1', 'true', 'yes', 'on')


def main() -> None:
    os.chdir(BASE_DIR)

    deployment = os.environ.get('TREEHOSTER_DEPLOYMENT', '').strip()
    data_dir = os.environ.get('TREEHOSTER_DATA_DIR', '').strip()
    db_name = os.environ.get('TREES_DB_NAME', 'trees').strip() or 'trees'
    auto_build = _env_truthy('TREEHOSTER_AUTO_BUILD', '1')
    use_postgres = _env_truthy('TREES_USE_POSTGRES', '0')

    if not use_postgres and auto_build and deployment:
        on_server = _env_truthy('ON_SERVER', '0')
        if on_server:
            db_path = BASE_DIR / f'{db_name}.sqlite3'
        else:
            db_path = BASE_DIR / '.deployments' / deployment / f'{db_name}.sqlite3'

        if not db_path.is_file():
            print(f'[treehoster] Database not found at {db_path}; building deployment "{deployment}"...', flush=True)
            cmd = [sys.executable, str(BASE_DIR / 'manage.py'), 'build_deployment', deployment]
            if data_dir:
                cmd.extend(['--data-dir', data_dir])
            subprocess.run(cmd, check=True)

    bind = os.environ.get('GUNICORN_BIND', '0.0.0.0:8000')
    workers = os.environ.get('GUNICORN_WORKERS', '3')
    gunicorn_cmd = [
        'gunicorn',
        '--bind', bind,
        '--workers', workers,
        '--access-logfile', '-',
        'treehoster.wsgi:application',
    ]
    print(f'[treehoster] Starting Gunicorn on {bind} ({workers} workers)...', flush=True)
    os.execvp('gunicorn', gunicorn_cmd)


if __name__ == '__main__':
    main()
