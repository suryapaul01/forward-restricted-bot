"""
Splitting files bigger than the bot upload limit (2000 MiB).

* FileSlice: a read-only window into a big file. Pyrogram uploads it like a
  normal file, so parts are sent straight from the original download with no
  extra disk space.
* Video parts: when ffmpeg is installed, videos are cut by time (stream copy,
  no re-encoding) so every part plays on its own.
"""
import asyncio
import io
import math
import os
import re
import shutil


class SplitError(Exception):
    pass


class FileSlice(io.RawIOBase):
    """Bytes [offset, offset+length) of a file, exposed as its own file."""

    def __init__(self, path, offset, length, name):
        super().__init__()
        self._file = open(path, "rb")
        self._offset = offset
        self._length = length
        self._pos = 0
        self.name = name

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self._pos

    def seek(self, pos, whence=io.SEEK_SET):
        if whence == io.SEEK_SET:
            new = pos
        elif whence == io.SEEK_CUR:
            new = self._pos + pos
        elif whence == io.SEEK_END:
            new = self._length + pos
        else:
            raise ValueError("invalid whence")
        self._pos = max(0, min(new, self._length))
        return self._pos

    def read(self, size=-1):
        remaining = self._length - self._pos
        if remaining <= 0:
            return b""
        if size is None or size < 0 or size > remaining:
            size = remaining
        self._file.seek(self._offset + self._pos)
        data = self._file.read(size)
        self._pos += len(data)
        return data

    def readinto(self, buffer):
        data = self.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def close(self):
        try:
            self._file.close()
        finally:
            super().close()


def binary_parts(path, file_name, part_size):
    """Yield (FileSlice, part_number, total_parts) covering the whole file.
    Parts are named like 7-Zip volumes: movie.mkv.001, movie.mkv.002 ..."""
    size = os.path.getsize(path)
    total = max(1, math.ceil(size / part_size))
    for index in range(total):
        offset = index * part_size
        length = min(part_size, size - offset)
        yield FileSlice(path, offset, length, f"{file_name}.{index + 1:03d}"), index + 1, total


def join_instructions(file_name, total):
    """How to put binary parts back together."""
    first = f"{file_name}.001"
    return (
        f"**How to join the {total} parts:**\n"
        f"> **Windows / Android / Mac:** open <code>{first}</code> with 7-Zip, ZArchiver or Keka "
        f"(\"Combine files\").\n"
        f"> **Windows (CMD):** <code>copy /b \"{file_name}.0*\" \"{file_name}\"</code>\n"
        f"> **Linux / Mac:** <code>cat \"{file_name}\".0* &gt; \"{file_name}\"</code>"
    )


# ---------------------------------------------------------------------------
# ffmpeg (optional)
# ---------------------------------------------------------------------------

def ffmpeg_path():
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:  # optional pip package that ships an ffmpeg binary
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


async def _run(cmd, timeout=1800):
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise SplitError("ffmpeg took too long")
    except asyncio.CancelledError:  # /cancel: don't leave ffmpeg running
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        raise
    return proc.returncode, out.decode(errors="ignore"), err.decode(errors="ignore")


async def probe_duration(path):
    """Duration in seconds using `ffmpeg -i` (no ffprobe needed)."""
    ff = ffmpeg_path()
    if not ff:
        return 0
    _, _, err = await _run([ff, "-hide_banner", "-i", path], timeout=120)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    if not m:
        return 0
    h, mnt, s = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + float(s)


async def _cut(ff, src, dst, start, duration):
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y",
           "-ss", f"{start:.3f}", "-i", src, "-t", f"{duration:.3f}",
           "-map", "0:v", "-map", "0:a?", "-sn", "-dn",
           "-c", "copy", "-avoid_negative_ts", "make_zero"]
    if dst.lower().endswith((".mp4", ".m4v", ".mov")):
        cmd += ["-movflags", "+faststart"]
    cmd.append(dst)
    code, _, err = await _run(cmd)
    if code != 0 or not os.path.exists(dst) or os.path.getsize(dst) == 0:
        raise SplitError(f"ffmpeg failed: {err.strip()[-300:]}")


async def video_parts(src, workdir, base_name, duration, part_limit):
    """Async-generate playable video parts, one at a time.
    Yields (path, part_number, estimated_total, start_seconds, part_seconds).
    The caller uploads and deletes each part before the next one is cut."""
    ff = ffmpeg_path()
    if not ff:
        raise SplitError("ffmpeg is not installed")
    if not duration or duration <= 0:
        duration = await probe_duration(src)
    if not duration or duration <= 0:
        raise SplitError("couldn't read the video duration")

    size = os.path.getsize(src)
    margin = 0.92  # bitrate varies, keep parts comfortably under the limit
    target = duration / max(1, math.ceil(size / (part_limit * margin)))
    name, ext = os.path.splitext(base_name)
    ext = ext or ".mp4"

    start, number = 0.0, 1
    while start < duration - 0.5:
        length = min(target, duration - start)
        path = os.path.join(workdir, f"{name}.part{number:02d}{ext}")
        for _ in range(4):
            await _cut(ff, src, path, start, length)
            part_size = os.path.getsize(path)
            if part_size <= part_limit:
                break
            length *= (part_limit * margin) / part_size
        else:
            raise SplitError("couldn't make a part small enough")
        remaining = duration - (start + length)
        estimated_total = number + max(0, math.ceil(remaining / target - 0.01))
        yield path, number, estimated_total, start, length
        start += length
        number += 1
