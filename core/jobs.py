# One background job at a time, a digest or a reset, run as `python -m core.cli` in a subprocess,
# so a digest's memory is returned when it ends and a crash never takes the server. The secret
# mask lives here too: this module loads nothing heavy, so the job never imports the MCP SDK.
from __future__ import annotations

import asyncio
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus

LOG = Path(tempfile.gettempdir()) / "pmb-job.log"

# cognee logs every task at INFO, which buries the report an agent needs
_JOB_ENV = {"PYTHONUNBUFFERED": "1", "LOG_LEVEL": "ERROR", "COGNEE_LOG_FILE": "false"}
_ANSI = re.compile(r"\x1b\[[0-9;]*m")

# Never in a reply or a log line, whatever an error or a passage quotes
SECRETS = ("EMBEDDING_API_KEY", "DB_PASSWORD")


def mask(text: str) -> str:
    """The text with the value of every secret replaced by the secret's name."""
    for key in SECRETS:
        value = os.environ.get(key)
        if value:
            # Percent-encoded as well: a password reaches a connection URL that way
            for form in {value, quote_plus(value)}:
                text = text.replace(form, f"[{key}]")
    return text


class Masked:
    """A text stream that masks secrets before a line reaches the container log or the job log.

    ponytail: masks per write, so a secret split across two writes gets through. Logging and
    print write a message whole; buffer a line here if a writer that splits appears.
    """

    def __init__(self, stream) -> None:
        self._stream = stream

    def write(self, text: str) -> int:
        return self._stream.write(mask(text))

    def writelines(self, lines) -> None:
        self.write("".join(lines))

    def __getattr__(self, name: str):
        return getattr(self._stream, name)


class Busy(RuntimeError):
    """Another job is still running, so this one was not started."""


@dataclass
class Job:
    action: str
    target: str
    process: asyncio.subprocess.Process
    # Part of the job's identity: a plain reset never joins a running reset of everything
    flags: tuple[str, ...] = ()
    started: float = field(default_factory=time.monotonic)
    reported: bool = False

    @property
    def running(self) -> bool:
        return self.process.returncode is None

    @property
    def elapsed(self) -> int:
        return int(time.monotonic() - self.started)

    @property
    def outcome(self) -> str:
        if self.running:
            return "running"
        code = self.process.returncode
        return "finished" if code == 0 else f"failed (exit {code})"


_current: Job | None = None

# The spawn awaits, so without this two calls both pass the busy check and both spawn
_starting = asyncio.Lock()


def current() -> Job | None:
    return _current


async def start(action: str, target: Path, *flags: str) -> Job:
    """Start a job. Refuses while another runs: two digests at once is how 2 GiB runs out."""
    global _current
    async with _starting:
        if _current and _current.running:
            raise Busy(f"a {_current.action} of {_current.target} is still running")
        with LOG.open("wb") as log:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "core.cli",
                action,
                str(target),
                *flags,
                stdout=log,
                stderr=asyncio.subprocess.STDOUT,
                env={**os.environ, **_JOB_ENV},
            )
        _current = Job(action, str(target), process, flags)
        return _current


async def wait(job: Job, seconds: float) -> bool:
    """True when the job ended within `seconds`. It keeps running either way."""
    try:
        await asyncio.wait_for(asyncio.shield(job.process.wait()), timeout=max(0.0, seconds))
    except TimeoutError:
        return False
    return True


def output(limit: int = 8000) -> str:
    """The tail of the job's log."""
    text = LOG.read_text(encoding="utf-8", errors="replace") if LOG.is_file() else ""
    lines = [line for line in _ANSI.sub("", text).splitlines() if line.strip()]
    return "\n".join(lines)[-limit:]
