import argparse
import hashlib
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
import venv


ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv"
PYTHON = VENV / "Scripts" / "python.exe"


def run(*command):
    subprocess.run(command, cwd=ROOT, check=True)


def prepare_environment():
    if sys.version_info[:2] not in {(3, 12), (3, 13), (3, 14)}:
        raise RuntimeError("Выберите в PyCharm Python 3.12, 3.13 или 3.14.")
    if not PYTHON.is_file():
        print("Создаю виртуальное окружение .venv.")
        venv.EnvBuilder(with_pip=True).create(VENV)

    requirements = ROOT / "requirements.txt"
    stamp = VENV / ".requirements.sha256"
    expected_hash = hashlib.sha256(requirements.read_bytes()).hexdigest()
    if not stamp.is_file() or stamp.read_text() != expected_hash:
        print("Устанавливаю зависимости проекта.")
        try:
            run(PYTHON, "-m", "pip", "install", "--disable-pip-version-check", "--no-cache-dir",
                "-r", requirements)
            run(PYTHON, "-m", "pip", "check")
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(
                "Не удалось установить или проверить зависимости Python. "
                "Проверьте вывод pip и доступ к индексу. "
                "Для другого индекса задайте PIP_INDEX_URL в конфигурации PyCharm."
            ) from exc
        stamp.write_text(expected_hash)

    env_file = ROOT / ".env"
    if not env_file.exists():
        template = (ROOT / ".env.example").read_text(encoding="utf-8")
        new_env = template.replace("replace-with-a-long-random-secret", secrets.token_urlsafe(48))
        new_env = new_env.replace("replace-with-a-strong-password", secrets.token_hex(24))
        env_file.write_text(new_env, encoding="utf-8")


def prepare_services():
    docker = shutil.which("docker")
    if docker is None:
        raise RuntimeError("Установите и запустите Docker Desktop.")

    print("Проверяю PostgreSQL и Redis в Docker.")
    run(docker, "compose", "up", "-d", "--no-recreate", "--wait", "--wait-timeout", "90", "db", "redis")
    redis_binding = subprocess.check_output(
        [docker, "compose", "port", "redis", "6379"], cwd=ROOT, text=True,
    ).strip()
    redis_port = int(redis_binding.rsplit(":", 1)[-1])
    run(PYTHON, "manage.py", "shell", "-c",
        "from django.conf import settings; from redis import Redis; "
        "from urllib.parse import urlsplit; "
        "urls = (settings.CELERY_BROKER_URL, settings.CELERY_RESULT_BACKEND); "
        f"assert all(urlsplit(url).port == {redis_port} for url in urls), "
        f"'Проверьте REDIS_URL и CELERY_RESULT_BACKEND в .env: ожидается порт {redis_port}'; "
        "assert all(Redis.from_url(url, socket_timeout=5).ping() for url in urls)")
    run(PYTHON, "manage.py", "check")
    run(PYTHON, "manage.py", "migrate", "--noinput")


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def serve(host, port):
    worker = subprocess.Popen(
        [PYTHON, "-m", "celery", "-A", "config", "worker", "--pool=solo", "--loglevel=INFO"],
        cwd=ROOT,
    )
    try:
        print(f"Откройте http://127.0.0.1:{port}/")
        server = subprocess.Popen(
            [PYTHON, "manage.py", "runserver", f"{host}:{port}", "--noreload"],
            cwd=ROOT,
        )
        try:
            while server.poll() is None and worker.poll() is None:
                time.sleep(0.25)
            if worker.poll() is not None:
                raise RuntimeError(f"Celery завершился с кодом {worker.returncode}.")
            return server.returncode
        finally:
            stop(server)
    finally:
        stop(worker)


def main():
    parser = argparse.ArgumentParser(description="Локальный запуск C2C Risk Analyzer")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--setup-only", action="store_true")
    args = parser.parse_args()
    try:
        if not args.setup_only:
            with socket.socket() as listener:
                listener.bind((args.host, args.port))
        os.environ.setdefault("PYTHONUNBUFFERED", "1")
        os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
        prepare_environment()
        prepare_services()
        return 0 if args.setup_only else serve(args.host, args.port)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Ошибка запуска: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
