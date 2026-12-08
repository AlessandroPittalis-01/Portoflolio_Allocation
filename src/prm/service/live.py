"""Real data fetched by the server itself, when a token holder asks for them.

Nothing is stored in the repository or in a bucket: the first token holder triggers the same four steps you run by hand
(stage 01 prices, 02 selection, 03 FX and returns, 16 snapshot), the result lives in the memory and the disk of the running
instance, and it is rebuilt when it is older than ``max_age_hours``. The data are used only for the calculations; the site
never returns them, only results.

The build runs INSIDE the request of the token holder (the page shows "downloading..."): on Cloud Run the processor is
fully available only while a request is being served, so a background thread could be starved. Only one build runs at a time.
If a rebuild fails the previous data keep being served; if the very first build fails, the status is "failed" and the next
verification tries again.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from pathlib import Path

from prm.config import REPO_ROOT
from prm.service.allocate import ServiceContext
from prm.service.snapshot import load_snapshot

log = logging.getLogger("prm.service.live")
STAGES = ("pipeline/01_sourcing.py", "pipeline/02_selection.py", "pipeline/03_fx_returns.py")


def run_pipeline(out: Path, repo: Path = REPO_ROOT, timeout: float = 420.0) -> None:
    """Run stages 01, 02, 03 and the export (16) in the repository folder. Raises RuntimeError with the tail of the output."""
    for script in (*STAGES, "pipeline/16_export_snapshot.py"):
        cmd = [sys.executable, script] + (["--out", str(out)] if script.endswith("16_export_snapshot.py") else [])
        done = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=timeout)
        if done.returncode != 0:
            tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-8:])
            raise RuntimeError(f"{script} failed (exit {done.returncode}):\n{tail}")


class StaticReal:
    """Real data already in memory (a snapshot folder given at start, or a test)."""

    def __init__(self, ctx: ServiceContext, manifest: dict | None = None):
        self._ctx, self._manifest = ctx, manifest

    def status(self) -> str:
        return "ready"

    def get(self):
        return self._ctx, self._manifest

    def ensure_built(self) -> str:
        return "ready"


class LiveReal:
    def __init__(self, folder: Path | str, *, max_age_hours: float = 24.0, runner=run_pipeline, loader=load_snapshot, clock=time.time):
        self.folder, self.max_age = Path(folder), max_age_hours * 3600.0
        self.runner, self.loader, self.clock = runner, loader, clock
        self._lock = threading.Lock()
        self._ctx = self._manifest = None
        self._built_at = 0.0
        self._failed = False

    def status(self) -> str:
        if self._lock.locked():
            return "building"
        if self._ctx is not None:
            return "ready"
        return "failed" if self._failed else "idle"

    def get(self):
        return (self._ctx, self._manifest) if self._ctx is not None else None

    def ensure_built(self) -> str:
        """Build when there is nothing yet or the data are old; wait if another request is already building. Returns the status."""
        fresh = self._ctx is not None and self.clock() - self._built_at < self.max_age
        if fresh:
            return "ready"
        if not self._lock.acquire(blocking=False):
            with self._lock:                                        # another request is building: wait for it, then use its result
                pass
            return self._outcome()
        try:
            log.info("real data: build started")
            self.runner(self.folder)
            data, manifest = self.loader(self.folder)
            self._ctx, self._manifest = ServiceContext.from_config(data), manifest
            self._built_at, self._failed = self.clock(), False
            log.info("real data: build finished, data up to %s", manifest.get("as_of"))
        except Exception:                                           # network, Yahoo, NBP, timeout...: details only in the log
            log.exception("real data: build failed")
            self._failed = self._ctx is None
        finally:
            self._lock.release()
        return self._outcome()

    def _outcome(self) -> str:
        """Result of a finished build, read from the data and not from the lock (another waiting request may already hold it)."""
        return "ready" if self._ctx is not None else "failed"
