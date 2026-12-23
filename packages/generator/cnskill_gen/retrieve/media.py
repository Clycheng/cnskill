"""视频和音频转成带时间点的文字。只处理用户上传的文件，临时文件用完即删。

先用 ffmpeg 取出声音并按 10 分钟切段，再逐段调用 /audio/transcriptions，最后合成一份 SRT。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from typing import Protocol

import httpx
import imageio_ffmpeg

AUDIO = (".mp3", ".m4a", ".wav", ".ogg", ".flac")
VIDEO = (".mp4", ".mov", ".webm", ".mkv")
SUPPORTED_MEDIA = AUDIO + VIDEO
SEGMENT_SECONDS = 600
DIRECT_BYTES = 20 * 1024 * 1024
_TIME = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{3})")


class MediaError(ValueError):
    pass


class Transcriber(Protocol):
    def srt(self, data: bytes, filename: str) -> str: ...


class ApiTranscriber:
    """用和大模型相同的服务。需要支持 SRT 输出的模型，默认 whisper-1。"""

    def __init__(self, base_url: str, api_key: str, model: str = "whisper-1", client: httpx.Client | None = None):
        self.url, self.key, self.model = f"{base_url.rstrip('/')}/audio/transcriptions", api_key, model
        self.client = client or httpx.Client(timeout=httpx.Timeout(300, connect=10))

    @classmethod
    def from_env(cls) -> "ApiTranscriber | None":
        base = os.environ.get("LLM_BASE_URL", "").strip()
        return cls(base, os.environ.get("LLM_API_KEY", "").strip(), os.environ.get("TRANSCRIBE_MODEL", "whisper-1").strip()) if base else None

    def srt(self, data: bytes, filename: str) -> str:
        problem = ""
        for _ in range(3):
            try:
                resp = self.client.post(self.url, headers={"Authorization": f"Bearer {self.key}"}, data={"model": self.model, "response_format": "srt", "prompt": "以下内容如果是中文，请用简体中文。"}, files={"file": (filename, data)})
            except httpx.HTTPError as exc:
                problem = exc.__class__.__name__
                continue
            if resp.status_code == 200:
                # 有的服务会把 SRT 再包一层 JSON
                if "json" in resp.headers.get("content-type", ""):
                    body = resp.json()
                    return body if isinstance(body, str) else str(body.get("text", ""))
                return resp.text
            problem = f"服务返回 {resp.status_code}"
            if resp.status_code < 500 and resp.status_code != 429:
                break
        raise MediaError(f"语音转文字失败：{problem}")


def _ffmpeg() -> str | None:
    """系统装了就用系统的，否则用随 Python 包附带的独立程序。"""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except RuntimeError:
        return None


def is_media(filename: str | None) -> bool:
    return PurePosixPath(filename or "").suffix.lower() in SUPPORTED_MEDIA


def shift(srt: str, seconds: int) -> str:
    def move(m: re.Match) -> str:
        h, mi, s, ms = map(int, m.groups())
        t = h * 3600 + mi * 60 + s + seconds
        return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d},{ms:03d}"

    return _TIME.sub(move, srt)


def _seconds(stamp: tuple[str, ...]) -> float:
    h, m, s, ms = map(int, stamp)
    return h * 3600 + m * 60 + s + ms / 1000


def drop_invented(srt: str, silences: list[tuple[float, float]]) -> str:
    """转写模型会在没人说话的地方编句子。删掉落在静音里的字幕，以及连续重复三次以上的句子。"""
    cues = []
    for block in re.split(r"\n\s*\n", srt.replace("\r\n", "\n")):
        times = _TIME.findall(block)
        lines = block.split("\n")
        at = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if at is None or len(times) < 2:
            continue
        start, end = _seconds(times[0]), _seconds(times[1])
        quiet = sum(max(0.0, min(end, b) - max(start, a)) for a, b in silences)
        text = "\n".join(lines[at + 1 :]).strip()
        if text and quiet < 0.8 * max(end - start, 0.1):
            cues.append((lines[at].strip(), text))
    same = lambda i: re.sub(r"\W+", "", cues[i][1])
    kept, i = [], 0
    while i < len(cues):
        j = i
        while j + 1 < len(cues) and same(j + 1) == same(i):
            j += 1
        kept += cues[i : i + 1] if j - i >= 2 else cues[i : j + 1]
        i = j + 1
    return "\n\n".join(f"{n}\n{when}\n{text}" for n, (when, text) in enumerate(kept, 1))


def _segments(data: bytes, suffix: str) -> tuple[list[bytes], list[tuple[float, float]]]:
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        if suffix in AUDIO and len(data) <= DIRECT_BYTES:
            return [data], []
        raise MediaError("服务器没有安装 ffmpeg，暂时只能处理 20MB 以内的音频")
    with tempfile.TemporaryDirectory(prefix="cnskill-media-") as tmp:
        src = Path(tmp) / f"in{suffix}"
        src.write_bytes(data)
        # 限定只读本地文件，防止媒体文件里夹带网址让服务器去访问
        cmd = [ffmpeg, "-nostdin", "-nostats", "-hide_banner", "-protocol_whitelist", "file,pipe", "-i", str(src), "-vn", "-af", "silencedetect=noise=-40dB:d=2", "-ac", "1", "-ar", "16000", "-b:a", "32k", "-f", "segment", "-segment_time", str(SEGMENT_SECONDS), str(Path(tmp) / "out%04d.mp3")]
        try:
            log = subprocess.run(cmd, check=True, capture_output=True, timeout=1800).stderr.decode("utf-8", "replace")
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            raise MediaError("读不出这个文件里的声音，可能已损坏或没有音轨") from exc
        starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
        ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", log)]
        ends += [float("inf")] * (len(starts) - len(ends))
        return [p.read_bytes() for p in sorted(Path(tmp).glob("out*.mp3"))], list(zip(starts, ends))


def to_srt(data: bytes, filename: str, transcriber: Transcriber, *, concurrency: int = 3) -> str:
    suffix = PurePosixPath(filename).suffix.lower()
    parts, silences = _segments(data, suffix)
    name = "audio.mp3" if _ffmpeg() else f"audio{suffix}"
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        texts = list(pool.map(lambda p: transcriber.srt(p, name), parts))
    if any("-->" not in t for t in texts if t.strip()):
        raise MediaError("转写结果没有时间点，请把 TRANSCRIBE_MODEL 换成支持 SRT 的模型")
    out = "\n\n".join(shift(t.strip(), i * SEGMENT_SECONDS) for i, t in enumerate(texts) if t.strip())
    out = drop_invented(out, silences)
    if not out:
        raise MediaError("没有听到说话内容")
    return out
