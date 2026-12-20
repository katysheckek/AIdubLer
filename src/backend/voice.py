import hashlib
import wave
import textwrap
from pathlib import Path
from typing import Literal
import re
from functools import lru_cache
from io import BytesIO
from threading import Lock

from fastapi import HTTPException
from pydantic import BaseModel, Field


class SpeechRequest(BaseModel):
    speaker: Literal["eugene", "aidar"] = "eugene"
    text: str = Field(min_length=1, max_length=12000)


REPEAT = "Прости, я не расслышал вопрос. Можешь повторить?"
_lock = Lock()
_tts_lock = Lock()


@lru_cache(maxsize=1)
def _model():
    from faster_whisper import WhisperModel

    try:
        return WhisperModel("small", device="cpu", compute_type="int8", local_files_only=True)
    except OSError:
        return WhisperModel("small", device="cpu", compute_type="int8")


def _samples(data):
    import av
    import numpy as np

    # Decode incrementally to enforce the time limit before inference.
    frames = []
    count = 0
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
    with av.open(BytesIO(data), mode="r") as container:
        for frame in container.decode(audio=0):
            frame.pts = None
            for mono in resampler.resample(frame):
                count += mono.samples
                if count > 65 * 16000:
                    raise HTTPException(400, "Запишите вопрос длиной до минуты.")
                frames.append(mono.to_ndarray().flatten())
        frames.extend(frame.to_ndarray().flatten() for frame in resampler.resample(None))
    return np.concatenate(frames)


def vocabulary(chunks) -> str:
    """Short terms introducing definitions in the current study material."""
    terms = {}
    pattern = re.compile(r"(?:^|[.!?]\s+)(?:\d+\s+)?([А-ЯЁ][а-яё]{3,}(?: [а-яё]{3,}){0,2})\s*(?:[—–]|-\w)", re.M)
    for chunk in chunks[:150]:
        for term in pattern.findall(chunk.text):
            terms[term.lower()] = None
            if len(terms) >= 20:
                return ", ".join(terms)
    return ", ".join(terms)


def transcribe(data: bytes, hotwords: str = "") -> str:
    if not data or len(data) > 4 * 1024 * 1024:
        raise HTTPException(400, "Нужна запись до 4 МиБ.")
    with _lock:
        try:
            model = _model()
        except Exception as error:
            raise HTTPException(503, "Не удалось загрузить Whisper. Для первого запуска нужен интернет.") from error
        try:
            samples = _samples(data)
            if len(samples) < 4000 or abs(samples).max() < 0.003:
                raise HTTPException(422, REPEAT)
            samples *= min(8.0, 0.85 / abs(samples).max())
            segments, _ = model.transcribe(
                samples, language="ru", vad_filter=True, beam_size=5,
                condition_on_previous_text=False, hotwords=hotwords or None,
            )
            parts = list(segments)
            if any(part.avg_logprob < -1.0 or part.no_speech_prob > 0.75 for part in parts):
                raise HTTPException(422, REPEAT)
            text = " ".join(segment.text.strip() for segment in parts).strip()
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(422, "Не удалось прочитать запись. Попробуйте ещё раз.") from error
    if not text or len(text) > 4000:
        raise HTTPException(422, REPEAT)
    return text


@lru_cache(maxsize=1)
def _speaker():
    import requests
    import torch

    torch.set_num_threads(4)
    path = Path(torch.hub.get_dir()) / "checkpoints" / "v5_6_ru.pt"
    expected = "04cc9b1d08ce38bcaa9d02c488d80d3e6806d17f7eaa7c95982f36a3cbf50b2e"
    if not path.exists():
        response = requests.get("https://models.silero.ai/models/tts/ru/v5_6_ru.pt", timeout=(10, 120))
        response.raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != expected:
            raise ValueError("Unexpected model file")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)
    with path.open("rb") as model:
        if hashlib.file_digest(model, "sha256").hexdigest() != expected:
            raise ValueError("Invalid cached model")
    return torch.package.PackageImporter(str(path)).load_pickle("tts_models", "model")


def synthesize(text: str, speaker: str = "eugene") -> bytes:
    text = re.sub(r"\[S\d+\]|[*_`#]", "", text).strip()
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    if not text:
        raise HTTPException(422, "Нет текста для озвучки.")
    buffer = BytesIO()
    with _tts_lock:
        try:
            model = _speaker()
            with wave.open(buffer, "wb") as wav:
                wav.setparams((1, 2, 24000, 0, "NONE", ""))
                for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
                    for chunk in textwrap.wrap(sentence, width=350):
                        if not re.search(r"\w", chunk):
                            continue
                        audio = model.apply_tts(text=chunk, speaker=speaker, sample_rate=24000)
                        wav.writeframes((audio.clamp(-1, 1) * 32767).short().numpy().tobytes())
                        wav.writeframes(bytes(4800))
        except Exception as error:
            raise HTTPException(503, "Не удалось озвучить ответ. Проверьте установку Silero.") from error
    return buffer.getvalue()
