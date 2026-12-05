"""One active episode per POSIX user, with conservative workload admission."""
from __future__ import annotations

import os
import stat
import tempfile
import time
from pathlib import Path

from .runtime import EpisodeCancelled

MIB = 1024 ** 2
GIB = 1024 ** 3
# Conservative planning estimates, not measured peak RSS or a host-wide guarantee.
PROFILE_MODEL_RESERVE = {'eco': 3 * GIB, 'balanced': 5 * GIB, 'advanced': 8 * GIB}


def available_memory():
    """Return min(system available RAM, applicable cgroup v2 headroom), in bytes."""
    values = []
    try:
        import psutil
        values.append(psutil.virtual_memory().available)
    except ImportError:
        try:
            for line in Path('/proc/meminfo').read_text().splitlines():
                if line.startswith('MemAvailable:'):
                    values.append(int(line.split()[1]) * 1024)
                    break
        except (OSError, ValueError, IndexError):
            pass
    try:
        relative = next(line.split(':', 2)[2] for line in Path('/proc/self/cgroup').read_text().splitlines() if line.startswith('0::'))
        root = Path('/sys/fs/cgroup').resolve()
        group = (root / relative.lstrip('/')).resolve()
        if not group.is_relative_to(root):
            raise ValueError('invalid cgroup location')
        # Containerized /proc may show a relative group whose mount is already rooted.
        if not group.exists():
            group = root
        for directory in (group, *group.parents):
            if not directory.is_relative_to(root):
                break
            try:
                limit = (directory / 'memory.max').read_text().strip()
                if limit != 'max':
                    current = int((directory / 'memory.current').read_text())
                    values.append(max(0, int(limit) - current))
            except (OSError, ValueError):
                continue
    except (OSError, ValueError, StopIteration, IndexError):
        pass
    return min(values) if values else None


def memory_requirement(backend='native', agent='oracle', profile='eco', model_bytes=None):
    """Admission budget includes service/checker processes, model, and OS headroom.

    Docker verification can overlap candidate/holder/checker containers. Reserve
    four 512 MiB container limits rather than charging only the agent container.
    Model storage size is only a lower bound for memory; add profile/context reserve.
    The provider may run outside WSL accounting, so do not subtract a claimed
    resident model size. Actual Windows host RAM must still be measured.
    """
    if backend not in ('native', 'docker') or profile not in PROFILE_MODEL_RESERVE:
        raise ValueError('invalid resource profile/backend')
    if agent in ('local', 'external') and backend != 'docker':
        raise ValueError('untrusted execution requires Docker')
    if backend == 'native':
        return 512 * MIB
    containers = 4 * 512 * MIB
    headroom = 1024 * MIB
    if agent != 'local':
        return containers + headroom
    size = model_bytes if type(model_bytes) is int and model_bytes > 0 else 0
    context_reserve = {'eco': 768 * MIB, 'balanced': 1280 * MIB, 'advanced': 2048 * MIB}[profile]
    model_reserve = size + context_reserve if size else PROFILE_MODEL_RESERVE[profile]
    return containers + headroom + model_reserve


class Admission:
    def __init__(self, root, cancel=None, *, backend='native', agent='oracle', profile='eco', model_bytes=None):
        self.root = Path(root)
        self.cancel = cancel
        self.fd = None
        self.required_ram = memory_requirement(backend, agent, profile, model_bytes)
        self.require_known_memory = backend == 'docker'

    def __enter__(self):
        import fcntl
        import shutil
        self.root.mkdir(parents=True, exist_ok=True)
        path = Path(tempfile.gettempdir()) / f'agentforge-{os.getuid()}.episode.lock'
        self.fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(self.fd)
            if info.st_uid != os.getuid() or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise RuntimeError('unsafe admission lock')
            deadline = time.monotonic() + 600
            while True:
                if self.cancel and self.cancel():
                    raise EpisodeCancelled('cancelled waiting for admission')
                try:
                    fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise RuntimeError('resource admission timeout')
                    time.sleep(.1)
            if shutil.disk_usage(self.root).free < 512 * MIB:
                raise RuntimeError('insufficient disk space')
            available = available_memory()
            if available is None and self.require_known_memory:
                raise RuntimeError('unable to assess available memory for Docker admission')
            if available is not None and available < self.required_ram:
                raise RuntimeError(f'insufficient available memory: {available // MIB} MiB available; {self.required_ram // MIB} MiB estimated workload reserve required')
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
