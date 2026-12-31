"""Entrada de contêiner do JARVIS AI.

Plataformas como o Render montam discos persistentes com dono ``root``. Este
script inicia como root, ajusta o dono de ``JARVIS_DATA_DIR`` para o usuário
sem privilégios ``jarvis`` e só então reduz privilégios para executar o
servidor. Se já estiver rodando sem ser root (ou fora do Linux), apenas
repassa o comando.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_USER = "jarvis"


def _drop_privileges(data_dir: Path) -> None:
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return

    import pwd

    try:
        entry = pwd.getpwnam(APP_USER)
    except KeyError:
        return

    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    if data_dir.exists():
        try:
            os.chown(data_dir, entry.pw_uid, entry.pw_gid)
        except OSError:
            pass
        for root, dirs, files in os.walk(data_dir):
            for name in (*dirs, *files):
                try:
                    os.chown(os.path.join(root, name), entry.pw_uid, entry.pw_gid)
                except OSError:
                    pass

    os.initgroups(APP_USER, entry.pw_gid)
    os.setgid(entry.pw_gid)
    os.setuid(entry.pw_uid)
    os.environ["HOME"] = entry.pw_dir
    os.environ["USER"] = APP_USER


def main() -> None:
    argv = sys.argv[1:] or ["python", "run.py"]
    data_dir = Path(os.environ.get("JARVIS_DATA_DIR") or "/app/data")
    _drop_privileges(data_dir)
    os.execvp(argv[0], argv)


if __name__ == "__main__":
    main()
