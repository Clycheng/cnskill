import httpx
import pytest

from cnskill_gen.parse.subtitle import parse_subtitle
from cnskill_gen.retrieve import media

SRT = "1\n00:00:01,000 --> 00:00:03,500\n先问客户现在怎么做\n"


class Fake:
    def __init__(self, texts):
        self.texts = list(texts)

    def srt(self, data, filename):
        return self.texts[int(data)]


def test_segments_keep_original_time(monkeypatch):
    monkeypatch.setattr(media, "_segments", lambda data, suffix: ([b"0", b"1"], []))
    srt = media.to_srt(b"x", "a.mp4", Fake([SRT, SRT.replace("先问", "再问")]))
    assert "00:10:01,000 --> 00:10:03,500" in srt
    assert [s.title for s in parse_subtitle(srt, "课").sections] == ["00:00:01", "00:10:01"]


def test_text_without_time_is_refused(monkeypatch):
    monkeypatch.setattr(media, "_segments", lambda data, suffix: ([b"0"], []))
    with pytest.raises(media.MediaError, match="时间点"):
        media.to_srt(b"x", "a.mp3", Fake(["只有文字"]))
    with pytest.raises(media.MediaError, match="没有听到"):
        media.to_srt(b"x", "a.mp3", Fake([""]))


def test_video_needs_ffmpeg(monkeypatch):
    monkeypatch.setattr(media, "_ffmpeg", lambda: None)
    with pytest.raises(media.MediaError, match="ffmpeg"):
        media.to_srt(b"x", "a.mp4", Fake([SRT]))


def test_error_message_hides_service_address():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401, text="secret")))
    with pytest.raises(media.MediaError) as e:
        media.ApiTranscriber("https://private.example/v1", "k", client=client).srt(b"x", "a.mp3")
    assert "private" not in str(e.value) and "secret" not in str(e.value)


def cue(a, b, text):
    return f"1\n00:00:{a:02d},000 --> 00:00:{b:02d},000\n{text}"


def test_words_invented_in_silence_are_dropped():
    srt = "\n\n".join([cue(0, 5, "真的说过"), cue(10, 20, "编出来的第八步"), cue(28, 34, "又说话了")])
    out = media.drop_invented(srt, [(5.2, 28.0)])
    assert "真的说过" in out and "又说话了" in out and "编出来" not in out


def test_repeated_loop_is_collapsed_but_normal_repeat_kept():
    loop = "\n\n".join(cue(i, i + 1, "谢谢观看") for i in range(4))
    assert media.drop_invented(loop, []).count("谢谢观看") == 1
    assert media.drop_invented("\n\n".join([cue(0, 1, "对"), cue(1, 2, "对")]), []).count("对") == 2


def test_real_file_finds_silence():
    import subprocess, tempfile, pathlib
    with tempfile.TemporaryDirectory() as tmp:
        wav = pathlib.Path(tmp) / "a.wav"
        subprocess.run([media._ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "sine=d=3", "-af", "apad=whole_dur=9", str(wav)], check=True)
        parts, silences = media._segments(wav.read_bytes(), ".wav")
    assert len(parts) == 1 and 2.5 < silences[0][0] < 3.5
