from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from src.single_instance import SingleInstance


class TestSingleInstance:
    def test_acquire_and_release(self, tmp_path: Path):
        lock = SingleInstance(lock_path=tmp_path / 'test.lock')
        assert lock.acquire() is True
        lock.release()
        assert lock.acquire() is True
        lock.release()

    def test_release_idempotent(self, tmp_path: Path):
        lock = SingleInstance(lock_path=tmp_path / 'test.lock')
        lock.acquire()
        lock.release()
        lock.release()

    def test_acquire_twice_same_instance(self, tmp_path: Path):
        lock = SingleInstance(lock_path=tmp_path / 'test.lock')
        assert lock.acquire() is True
        assert lock.acquire() is True
        lock.release()

    def test_second_instance_fails(self, tmp_path: Path):
        lock_path = tmp_path / 'test.lock'
        lock = SingleInstance(lock_path=lock_path)
        assert lock.acquire() is True

        project_root = Path(__file__).resolve().parent.parent
        result = subprocess.run(
            [
                sys.executable, '-c',
                'from src.single_instance import SingleInstance; '
                'import sys; '
                f'sys.exit(0 if SingleInstance(lock_path=r"{lock_path}").acquire() else 1)',
            ],
            capture_output=True,
            cwd=str(project_root),
        )
        assert result.returncode != 0

        lock.release()
