"""The crash log: readings are saved to a file on disk before Postgres sees them.

This is the same idea as Postgres's own write-ahead log. Forcing data to disk
(fsync) is slow, so many readings share one fsync instead of doing one each.

The log is a folder of small files called segments. New readings go into the
newest segment. The batch writer closes it, loads it into Postgres, and only
then deletes it.
"""

import asyncio
import os
import time
from pathlib import Path


class CrashLog:
    def __init__(self, folder: str, flush_seconds: float):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.flush_seconds = flush_seconds
        self._pending: list[str] = []
        self._saved: asyncio.Future | None = None  # finishes when _pending is on disk
        self._lock = asyncio.Lock()  # one flush or rotation at a time
        self._file = None  # current segment, opened on the first write

    async def append(self, line: str) -> None:
        """Add one line. Returns only once it is safely on disk."""
        if self._saved is None:
            self._saved = asyncio.get_running_loop().create_future()
        self._pending.append(line)
        # Many drones wait on the same future. shield() stops one drone
        # disconnecting from cancelling it for all the others.
        await asyncio.shield(self._saved)

    async def flush(self) -> None:
        """Write everything waiting to disk with a single fsync."""
        async with self._lock:
            if not self._pending:
                return
            lines, saved = self._pending, self._saved
            self._pending, self._saved = [], None
            try:
                # In a thread, so slow disks don't freeze the live map.
                await asyncio.to_thread(self._write, lines)
            except OSError as error:
                saved.set_exception(error)
                saved.exception()  # mark as seen, in case nobody is waiting now
            else:
                saved.set_result(None)

    def _write(self, lines: list[str]) -> None:
        if self._file is None:
            path = self.folder / f"{time.time_ns():020d}.log"
            self._file = open(path, "ab", buffering=0)
            self._sync_folder()
        size_before = self._file.tell()
        try:
            data = memoryview("".join(line + "\n" for line in lines).encode())
            while data:  # an unbuffered write may only take part of the data
                data = data[self._file.write(data):]
            os.fsync(self._file.fileno())
        except OSError:
            # Don't leave half a line for the next write to land on.
            self._file.truncate(size_before)
            self._file.seek(size_before)
            raise

    def _sync_folder(self) -> None:
        """Make sure the new file's name is on disk too, not only its contents."""
        if os.name == "nt":
            return  # Windows can't fsync a folder
        fd = os.open(self.folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    async def run_flusher(self) -> None:
        while True:
            await asyncio.sleep(self.flush_seconds)
            await self.flush()

    async def close_segment(self) -> list[Path]:
        """Finish the current file and return every finished file, oldest first.

        Listing them under the same lock matters: otherwise a new file could
        appear in the list while it is still being written to.
        """
        async with self._lock:
            if self._file is not None:
                self._file.close()
                self._file = None
            return sorted(self.folder.glob("*.log"))
