"""Single Railway Discord-gateway lease on the persistent volume.

Locking is advisory and process-local to a shared filesystem; Railway is
configured for exactly one replica. This closes overlap on one volume but
is not a distributed lock for a future PostgreSQL/multi-region deployment.
"""
import os
from pathlib import Path
from config import DATA_DIR

class WorkerAlreadyRunning(RuntimeError):
    pass

class DiscordWorkerLock:
    def __init__(self, path=None):
        self.path=Path(path) if path is not None else DATA_DIR/'discord-worker.lock'
        self.file=None

    def acquire(self):
        if self.file is not None:
            raise RuntimeError('Worker lock already acquired by this object')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        handle=open(self.path,'a+b')
        try:
            if os.name == 'nt':
                import msvcrt
                handle.seek(0)
                handle.write(b'0')
                handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except (BlockingIOError, OSError):
            handle.close()
            raise WorkerAlreadyRunning('Another Discord gateway holds the persistent data lock') from None
        self.file=handle
        return self

    def release(self):
        if self.file is None:
            return
        try:
            if os.name == 'nt':
                import msvcrt
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(),msvcrt.LK_UNLCK,1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(),fcntl.LOCK_UN)
        finally:
            self.file.close()
            self.file=None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, exc_type, exc, tb):
        self.release()
