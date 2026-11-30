"""Latin -> English with a local LLM served by Ollama.

Measured against Evelyn-White's Loeb on 120 passages of Ausonius and Paulinus
of Pella (eval_mt.py), a 27B general model translating directly beat the latin
repo's fine-tuned NLLB models clearly -- chrF++ 36.8 against 28.3, LaBSE
meaning similarity 0.80 against 0.70 -- while reproducing almost none of the
reference verbatim (0.1% of its 8-grams), so it is translating, not reciting a
Loeb it has read. Post-editing the NLLB draft instead did not help.

A book selects it with `mt_model: "ollama:<model>"`. The prompt names the work
being translated (the chapter title), because a bare passage of Arator or
Sedulius is often ambiguous without knowing it is the Acts or the Gospels.

mt_cache keys on `model_name`, which includes the model, the prompt version and
the context, so a rebuild reuses every passage already translated and a change
of prompt or work is never served a stale translation.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HOST = os.environ.get("OLLAMA_HOST_URL", "http://localhost:11434")
PROMPT_VERSION = "v1"
PROMPT = ("Translate this Latin verse{ctx} into plain, accurate English prose. Keep every "
          "clause and name; add nothing. Reply with the translation only.\n\n{src}")
_PREAMBLE = re.compile(r"^(here is|here's|translation|english)\b[^\n]*:\s*\n", re.I)


def clean(out: str) -> str:
    """The translation alone: no reasoning, preamble, quotes or line breaks."""
    out = re.sub(r"(?s)<think>.*?</think>", "", out).strip()
    out = _PREAMBLE.sub("", out).strip()
    out = re.sub(r"\s*\n\s*", " ", out)
    if len(out) > 1 and out[0] in "\"“" and out[-1] in "\"”":
        out = out[1:-1].strip()
    return out


class Looped(RuntimeError):
    """The model repeated itself until Ollama aborted the reply."""


class OllamaTranslator:
    """A callable translator: list of Latin passages -> list of English."""

    def __init__(self, model: str, *, context: str = "", host: str = HOST,
                 workers: int = 1, timeout: int = 900):
        self.model = model
        self.context = context
        self.host = host.rstrip("/")
        self.workers = workers
        self.timeout = timeout
        ctx_id = hashlib.sha1(context.encode("utf-8")).hexdigest()[:10] if context else "-"
        # mt_cache keys on this.
        self.model_name = f"ollama:{model}:{PROMPT_VERSION}:{ctx_id}"

    def for_context(self, context: str) -> "OllamaTranslator":
        return OllamaTranslator(self.model, context=context, host=self.host,
                                workers=self.workers, timeout=self.timeout)

    def _chat(self, prompt: str, *, json_format: bool | dict = False,
              max_tokens: int | None = None) -> str:
        body = {"model": self.model, "stream": False, "think": False,
                "options": {"temperature": 0, "num_ctx": 4096},
                "messages": [{"role": "user", "content": prompt}]}
        if json_format:
            body["format"] = "json" if json_format is True else json_format
        if max_tokens is not None:
            body["options"]["num_predict"] = max_tokens
        req = urllib.request.Request(f"{self.host}/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        # Ollama answers 500 now and then on a long run (a model reload, memory
        # pressure from another job on the GPU): wait and ask again rather than
        # lose hours of a book's translation to one bad reply.
        for attempt in range(6):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.load(r)["message"]["content"]
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
                if attempt == 5:
                    raise
                code = getattr(exc, "code", None)
                if code is not None and code < 500:
                    raise
                if code == 500 and b"repeat limit" in (exc.read() or b""):
                    # The model looped and Ollama stopped it: asking again
                    # with the same input loops again.
                    raise Looped() from exc
                time.sleep(10 * (attempt + 1))
        raise AssertionError("unreachable")

    def one(self, text: str) -> str:
        # An editor's row of dots for a lacuna (". . . . . .") sets the model
        # copying dots until Ollama aborts it: send an ellipsis instead.
        text = re.sub(r"(?:\.\s*){4,}", "… ", text).strip()
        try:
            return self._one(text)
        except Looped:
            return "[not translated]"

    def _one(self, text: str) -> str:
        ctx = f" ({self.context})" if self.context else ""
        out = clean(self._chat(PROMPT.format(ctx=ctx, src=text)))
        if not out or not 0.3 <= len(out) / max(1, len(text)) <= 4:
            # An empty reply or a commentary instead of a translation: once more
            # without the context, which is what usually sets it off.
            again = clean(self._chat(PROMPT.format(ctx="", src=text)))
            if again and (not out or abs(len(again) / max(1, len(text)) - 1.3)
                          < abs(len(out) / max(1, len(text)) - 1.3)):
                out = again
        return out or "[not translated]"

    def __call__(self, texts: list[str]) -> list[str]:
        if self.workers <= 1:
            return [self.one(t) for t in texts]
        with ThreadPoolExecutor(self.workers) as pool:
            return list(pool.map(self.one, texts))

    def close(self) -> None:
        pass


def context_for(title: str, author: str) -> str:
    """The work a chapter is from, as the prompt names it."""
    names = [a.strip() for a in re.split(r",| and ", author or "") if a.strip()]
    if not names or any(n.split()[0] in title for n in names):
        return title
    return f"{author}, {title}"
