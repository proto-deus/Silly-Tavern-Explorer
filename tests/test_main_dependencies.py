from __future__ import annotations

import importlib.util
from unittest.mock import patch


class TestCheckDependencies:
    def test_returns_empty_in_working_env(self):
        from main import _check_dependencies
        assert _check_dependencies() == []

    def test_detects_missing_package(self):
        from main import _check_dependencies
        real_find_spec = importlib.util.find_spec

        def fake_find_spec(name, *args, **kwargs):
            if name == 'tiktoken':
                return None
            return real_find_spec(name, *args, **kwargs)

        with patch.object(importlib.util, 'find_spec', new=fake_find_spec):
            missing = _check_dependencies()
            assert 'tiktoken' in missing
            assert len(missing) == 1

    def test_detects_multiple_missing(self):
        from main import _check_dependencies
        real_find_spec = importlib.util.find_spec

        def fake_find_spec(name, *args, **kwargs):
            if name in ('tiktoken', 'requests'):
                return None
            return real_find_spec(name, *args, **kwargs)

        with patch.object(importlib.util, 'find_spec', new=fake_find_spec):
            missing = _check_dependencies()
            assert 'tiktoken' in missing
            assert 'requests' in missing
            assert len(missing) == 2

    def test_every_requirement_is_checked_at_startup(self):
        """A package in requirements.txt but not in the startup check is a
        silent failure: the app starts and then misbehaves later.

        cryptography matters most - without it the API keys quietly fall back
        to plain text instead of being encrypted.
        """
        import re
        from pathlib import Path

        from main import _check_dependencies

        reqs = Path(__file__).resolve().parent.parent / 'requirements.txt'
        # Distribution name -> import name, where the two differ.
        alias = {'pillow': 'PIL'}
        modules = set()
        for line in reqs.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            dist = re.split(r'[<>=!\[]', line)[0].strip()
            modules.add(alias.get(dist.lower(), dist))

        real_find_spec = importlib.util.find_spec
        for module in sorted(modules):
            def only_this_missing(name, _target=module, **_kwargs):
                return None if name == _target else real_find_spec(name)

            with patch.object(importlib.util, 'find_spec', new=only_this_missing):
                missing = _check_dependencies()
            assert module in missing, (
                f'{module} is in requirements.txt but is not checked by '
                f'_check_dependencies(), so a broken install starts silently'
            )
