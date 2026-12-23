"""Picture transcription through an OpenAI-compatible multimodal model.

Part of a document's content sits in pictures: scanned pages, architecture diagrams, screenshots, charts.
preprocess extracts or renders them and hands the bytes here; the text that comes back is put where the
picture sits in the document. A picture the model cannot read costs its own text and is counted as not
transcribed. It never costs the document.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
from collections.abc import Callable

from . import prompts
from .config import Config, ModelConfig
from .runner import THINK

log = logging.getLogger("kwiki.vision")

LONGEST_SIDE = 1600  # pixels: small print stays legible without a slow upload
CALL_TIMEOUT_S = 120  # no single picture is worth waiting longer
GIVE_UP_AFTER = 3  # failures in a row, with nothing read yet: this endpoint cannot read pictures


def data_url(picture: bytes) -> str:
    """A picture as a JPEG data URL of at most LONGEST_SIDE on its longest side. Bytes Pillow cannot decode
    are passed on as they are and the model server rejects them."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(picture)) as source:
            image = source.convert("RGB")
            if "A" in source.getbands():  # keep transparent diagrams on white rather than on black
                image = Image.new("RGB", source.size, "white")
                image.paste(source, mask=source.getchannel("A"))
    except Exception:
        mime = "png" if picture[:8] == b"\x89PNG\r\n\x1a\n" else "jpeg"
        return f"data:image/{mime};base64,{base64.b64encode(picture).decode()}"
    image.thumbnail((LONGEST_SIDE, LONGEST_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


class Vision:
    """Sends pictures to models.vision. transcribe() is synchronous because document conversion runs in a
    worker thread; it owns an event loop for the duration of one call."""

    def __init__(self, model: Callable[[], ModelConfig], client_factory, concurrency: int, max_per_doc: int,
                 prompts_dir=None):
        self.model, self.client_factory = model, client_factory
        self.concurrency, self.max_per_doc = max(1, concurrency), max_per_doc
        self.prompt = prompts.load("image_transcription", prompts_dir).strip()

    @classmethod
    def from_config(cls, cfg: Config, client_factory, prompts_dir=None) -> "Vision | None":
        """None when picture transcription is switched off."""
        if not cfg.transcribe_images:
            return None
        return cls(lambda: cfg.model_for("vision"), client_factory, cfg.max_concurrency, cfg.max_images_per_doc,
                   prompts.resolve_prompts(cfg, prompts_dir, names={"image_transcription"}))

    def transcribe(self, pictures: list[bytes]) -> list[str | None]:
        """The model's text for each picture, in order. None where there is none: the picture was past
        max_per_doc, or the model failed on it."""
        kept = pictures[:self.max_per_doc]
        if not kept:
            return [None] * len(pictures)
        return asyncio.run(self._transcribe(kept)) + [None] * (len(pictures) - len(kept))

    async def _transcribe(self, pictures: list[bytes]) -> list[str | None]:
        model = self.model()
        client = self.client_factory(model)
        gate = asyncio.Semaphore(self.concurrency)
        failures, read, broken = 0, 0, False

        async def one(picture: bytes) -> str | None:
            nonlocal failures, read, broken
            if broken:
                return None
            async with gate:
                if broken:
                    return None
                try:
                    text = await self._describe(client, model, picture)
                except Exception as exc:  # transport errors, a text-only model rejecting the picture, timeouts
                    failures += 1
                    broken = failures >= GIVE_UP_AFTER and not read
                    log.warning("picture not transcribed (%s: %s)", type(exc).__name__, exc)
                    return None
                read += 1
                return text or None

        try:
            return await asyncio.gather(*(one(picture) for picture in pictures))
        finally:
            from .pipeline import default_client_factory

            if self.client_factory is default_client_factory:
                await client.close()

    async def _describe(self, client, model: ModelConfig, picture: bytes) -> str:
        extra = {"extra_body": model.extra_body} if model.extra_body else {}
        resp = await client.chat.completions.create(
            model=model.model, temperature=model.temperature, max_tokens=model.max_tokens,
            timeout=min(model.timeout_s, CALL_TIMEOUT_S), **extra,
            messages=[{"role": "user", "content": [
                {"type": "text", "text": self.prompt},
                {"type": "image_url", "image_url": {"url": data_url(picture)}},
            ]}],
        )
        return THINK.sub("", resp.choices[0].message.content or "").strip()
