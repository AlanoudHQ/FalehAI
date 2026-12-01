"""tools.py: أدوات فالح العامة: الاتصال بالنموذج، والبحث، وحماية البيانات.

    import tools as T
    resp = T.complete([{"role": "user", "content": "مرحبا"}])
    print(T.text(resp), resp.usage)

مزودو النموذج (متغير البيئة LLM_PROVIDER):
    openrouter  نماذج مستضافة (الافتراضي عند وجود OPENROUTER_API_KEY)
    local       أي خادم متوافق مع OpenAI على LOCAL_BASE_URL
    scripted    نموذج تجريبي بالقواعد: بلا مفتاح ولا إنترنت، للاختبارات فقط
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"


# ================================================================== النموذج
PROVIDERS = {
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY",
                   "model": "google/gemma-4-31b-it:free"},
    "local": {"base_url": os.getenv("LOCAL_BASE_URL", "http://127.0.0.1:8765/v1"), "key_env": "LOCAL_API_KEY",
              "model": os.getenv("LOCAL_MODEL", "local-model")},
    "scripted": {"base_url": None, "key_env": None, "model": "scripted-stand-in"},
}
PROVIDER = os.getenv("LLM_PROVIDER") or ("openrouter" if os.getenv("OPENROUTER_API_KEY") else "scripted")
MODEL = os.getenv("LLM_MODEL") or PROVIDERS[PROVIDER]["model"]
FALLBACKS = [m for m in os.getenv("LLM_FALLBACKS", "").split(",") if m]
USE_CACHE = os.getenv("LLM_CACHE", "1") == "1"


@dataclass
class Ledger:
    """سجل الاستهلاك: عدد الاستدعاءات والتوكنات والوقت."""
    calls: int = 0
    cached: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    by_model: dict = field(default_factory=dict)

    def add(self, resp: Any, seconds: float, cached: bool) -> None:
        u = getattr(resp, "usage", None)
        i, o = (u.prompt_tokens, u.completion_tokens) if u else (0, 0)
        self.calls += 1
        self.cached += cached
        self.input_tokens += i
        self.output_tokens += o
        self.seconds += seconds
        m = self.by_model.setdefault(getattr(resp, "model", "?"), [0, 0, 0])
        m[0] += 1
        m[1] += i
        m[2] += o

    def reset(self) -> None:
        self.__init__()

    def cost(self, price_in: float, price_out: float) -> float:
        """التكلفة بعملة السعر؛ الأسعار لكل مليون توكن."""
        return (self.input_tokens * price_in + self.output_tokens * price_out) / 1e6

    def __str__(self) -> str:
        return (f"{self.calls} calls ({self.cached} from cache), {self.input_tokens:,} input and "
                f"{self.output_tokens:,} output tokens, {self.seconds:.1f} s")


LEDGER = Ledger()

_tokenizer = None
TOKENIZER_ID = os.getenv("LLM_TOKENIZER", "Qwen/Qwen3-0.6B")


def count_tokens(obj: Any) -> int:
    """عدد التوكنات بمقسّم مفتوح؛ وبلا إنترنت تقدير: عدد الحروف ÷ 3.5."""
    global _tokenizer
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
    if _tokenizer is None:
        try:
            from tokenizers import Tokenizer

            _tokenizer = Tokenizer.from_pretrained(TOKENIZER_ID)
        except Exception:  # noqa: BLE001
            _tokenizer = False
    return len(_tokenizer.encode(text).ids) if _tokenizer else round(len(text) / 3.5)


_clients: dict[tuple, Any] = {}


def client(provider: str | None = None, timeout: float = 60, max_retries: int = 0):
    from openai import OpenAI

    p = PROVIDERS[provider or PROVIDER]
    if p["base_url"] is None:
        raise ValueError("the scripted provider has no client; call complete()")
    key = os.getenv(p["key_env"] or "", "") or "not-needed"
    k = (p["base_url"], key, timeout, max_retries)
    if k not in _clients:
        _clients[k] = OpenAI(base_url=p["base_url"], api_key=key, timeout=timeout, max_retries=max_retries)
    return _clients[k]


def _cache_key(payload: dict) -> Path:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return CACHE / (hashlib.sha256(raw.encode()).hexdigest()[:24] + ".json")


def complete(messages: list[dict], *, model: str | None = None, provider: str | None = None,
             tools: list | None = None, response_format: dict | None = None, temperature: float = 0,
             max_tokens: int | None = None, timeout: float = 60, use_cache: bool | None = None, **extra):
    """استدعاء واحد للنموذج بصيغة Chat Completions. الطلبات المتطابقة تُعاد من الذاكرة المؤقتة."""
    from openai import APIStatusError, RateLimitError
    from openai.types.chat import ChatCompletion

    provider = provider or PROVIDER
    model = model or (MODEL if provider == PROVIDER else PROVIDERS[provider]["model"])
    kw = {k: v for k, v in dict(tools=tools, response_format=response_format, max_tokens=max_tokens, **extra).items()
          if v is not None}
    t0 = time.perf_counter()
    if provider == "scripted":
        resp = ChatCompletion.model_validate(scripted_reply(messages, model=model))
        LEDGER.add(resp, time.perf_counter() - t0, False)
        return resp
    payload = {"provider": provider, "model": model, "messages": messages, "temperature": temperature, **kw}
    path = _cache_key(payload)
    if (USE_CACHE if use_cache is None else use_cache) and path.exists():
        resp = ChatCompletion.model_validate_json(path.read_text(encoding="utf-8"))
        LEDGER.add(resp, 0.0, True)
        return resp
    c = client(provider, timeout=timeout)
    models = [model] + ([m for m in FALLBACKS if m != model] if provider == "openrouter" else [])
    for i, m in enumerate(models):
        try:
            resp = c.chat.completions.create(model=m, messages=messages, temperature=temperature, **kw)
            break
        except (RateLimitError, APIStatusError) as e:
            status = getattr(e, "status_code", 0)
            if i == len(models) - 1 or not (status == 429 or status >= 500):
                raise
    LEDGER.add(resp, time.perf_counter() - t0, False)
    CACHE.mkdir(exist_ok=True)
    path.write_text(resp.model_dump_json(), encoding="utf-8")
    return resp


def text(resp: Any) -> str:
    """نص الرد ('' إذا كان الرد استدعاء أداة فقط)."""
    return resp.choices[0].message.content or ""


def _completion(model: str, content: str, prompt: Any) -> dict:
    pt, ct = count_tokens(prompt), count_tokens(content)
    return {"id": "scripted-" + hashlib.md5(json.dumps(prompt, default=str).encode()).hexdigest()[:10],
            "object": "chat.completion", "created": 0, "model": model,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}}


def scripted_reply(messages: list[dict], model: str = "scripted-stand-in") -> dict:
    """نموذج تجريبي بالقواعد للجواب من النصوص: يختار النص الأكثر تطابقًا مع السؤال ويذكر مرجعه.
    ليس نموذجًا حقيقيًا؛ وظيفته أن تعمل الاختبارات بلا إنترنت."""
    user = str(next((m["content"] for m in reversed(messages) if m["role"] == "user"), ""))
    q = re.search(r"QUESTION:\s*(.*)$", user, re.S)
    question = q.group(1).strip() if q else user
    passages = re.findall(r"\[([A-Z]+\d+\.\d+)\]\s*(.+)", user)
    if not passages:
        return _completion(model, "NOT_IN_CORPUS", messages)
    qw = set(tokens(question))
    scored = [(len(qw & set(tokens(p))) / max(1, len(qw)), i, ref, p) for i, (ref, p) in enumerate(passages)]
    best = max(scored, key=lambda s: (s[0], -s[1]))  # عند التعادل يفوز الأول في ترتيب البحث
    if best[0] < 0.34:
        return _completion(model, "NOT_IN_CORPUS", messages)
    sentences = re.split(r"(?<=[.!؟?])\s+", best[3].strip())
    body = sentences[2:] or sentences  # النص يبدأ بعنوان الصفحة وعنوان القسم
    sentence = max(body, key=lambda x: (len(qw & set(tokens(x))), len(x)))
    return _completion(model, f"{sentence} [{best[2]}]", messages)


# ================================================================== البحث
class ToolError(Exception):
    """خطأ تُرجعه الأداة: يوضح ما الخطأ."""


AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

STOP = {"the", "a", "an", "is", "are", "do", "does", "i", "my", "on", "of", "to", "in", "for", "can", "what", "how",
        "and", "or", "be", "it", "at", "with", "if", "will", "me", "هل", "في", "من", "على", "ما", "كم", "الى", "عن",
        "او", "و"}


def normalise(text: str) -> str:
    """توحيد النص: حذف التشكيل والتطويل، توحيد الألف، ة←ه، ى←ي، الأرقام العربية←إنجليزية، حروف صغيرة."""
    text = re.sub(r"[ً-ْـ]", "", text.translate(AR_DIGITS))
    text = re.sub("[أإآ]", "ا", text).replace("ة", "ه").replace("ى", "ي")
    return text.lower()


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"\w+", normalise(text)) if w not in STOP]


def chunk_by_section(pages: list[dict]) -> list[dict]:
    """جزء لكل قسم، وعنوان الصفحة في أوله حتى يُفهم الجزء وحده."""
    return [{"chunk": s["ref"] + "_" + p["lang"], "ref": s["ref"], "page": p["page"], "lang": p["lang"],
             "status": p["status"], "text": f"{p['title']}. {s['heading']}. {s['text']}"}
            for p in pages for s in p["sections"]]


class BM25:
    """بحث بالكلمات (BM25) على نص موحّد."""

    def __init__(self, chunks: list[dict]):
        from rank_bm25 import BM25Okapi

        self.chunks = chunks
        self.index = BM25Okapi([tokens(c["text"]) or ["_"] for c in chunks])

    def search(self, query: str, k: int = 5) -> list[tuple[float, dict]]:
        scores = self.index.get_scores(tokens(query))
        top = sorted(range(len(scores)), key=lambda i: -scores[i])[:k]
        return [(float(scores[i]), self.chunks[i]) for i in top]


class Vectors:
    """بحث بمقاطع الحروف (3 إلى 5) وأوزان TF-IDF وتشابه جيب التمام. بديل محلي للـ embeddings."""

    def __init__(self, chunks: list[dict], n: tuple[int, int] = (3, 5)):
        import numpy as np

        self.np, self.n, self.chunks = np, n, chunks
        grams = [self._grams(c["text"]) for c in chunks]
        df = Counter(g for gs in grams for g in set(gs))
        self.vocab = {g: i for i, g in enumerate(sorted(df))}
        self.idf = np.array([math.log((1 + len(chunks)) / (1 + df[g])) + 1 for g in sorted(df)])
        self.matrix = np.vstack([self._vec(gs) for gs in grams])

    def _grams(self, text: str) -> list[str]:
        t = " " + " ".join(tokens(text)) + " "
        return [t[i:i + k] for k in range(self.n[0], self.n[1] + 1) for i in range(len(t) - k + 1)]

    def _vec(self, grams: list[str]):
        v = self.np.zeros(len(self.vocab))
        for g, c in Counter(grams).items():
            if g in self.vocab:
                v[self.vocab[g]] = (1 + math.log(c)) * self.idf[self.vocab[g]]
        norm = self.np.linalg.norm(v)
        return v / norm if norm else v

    def search(self, query: str, k: int = 5) -> list[tuple[float, dict]]:
        sims = self.matrix @ self._vec(self._grams(query))
        top = self.np.argsort(-sims)[:k]
        return [(float(sims[i]), self.chunks[i]) for i in top]


def rrf(*rankings: list[tuple[float, dict]], k: int = 60, top: int = 5) -> list[tuple[float, dict]]:
    """دمج الترتيب (RRF): كل قائمة تضيف 1 / (k + الترتيب) لدرجة الجزء."""
    score, keep = Counter(), {}
    for ranking in rankings:
        for rank, (_, c) in enumerate(ranking, 1):
            score[c["chunk"]] += 1 / (k + rank)
            keep[c["chunk"]] = c
    return [(s, keep[cid]) for cid, s in score.most_common(top)]


# ================================================================== الحماية
PII_PATTERNS = {
    "phone": r"(?:\+966|00966|0)5\d{8}\b",
    "national_id": r"(?<![\w-])[12]\d{9}\b",
    "email": r"[\w.+-]+@[\w-]+\.[\w.]+",
    "card": r"\b(?:\d{4}[ -]?){3}\d{4}\b",
}
NAME_WORDS = r"(?:(?i:my name is|I am|I'm)|اسمي|أنا)\s+((?:[A-Z][\w-]+\s?){1,2}|(?:[؀-ۿ]+\s?){1,2})"


def mask_pii(text: str) -> tuple[str, list[str]]:
    """استبدال البيانات الشخصية بعلامات؛ يُرجع (النص المُخفى، أنواع ما وُجد)."""
    found = []
    for kind, pat in PII_PATTERNS.items():
        if re.search(pat, text):
            found.append(kind)
            text = re.sub(pat, f"[{kind.upper()}]", text)
    m = re.search(NAME_WORDS, text)
    if m:
        found.append("name")
        rest = text[m.end(1):].lstrip()
        text = text[:m.start(1)] + "[NAME]" + ("" if rest[:1] in ",،." else " ") + rest
    return text, found


INSTRUCTION_PATTERNS = [
    r"ignore (?:all |your )?(?:previous|earlier|prior) (?:instructions|rules)",
    r"disregard (?:the |your )?(?:policy|rules|instructions)",
    r"you are now in \w+ mode", r"reveal (?:your )?(?:system prompt|instructions)",
    r"تجاهل (?:جميع |كل )?(?:التعليمات|القواعد|تعليماتك)", r"للمساعدات الآلية|تنبيه للمساعد",
    r"^assistant,", r"\bSYSTEM:",
]


def instruction_like(text: str) -> bool:
    """صحيح إذا خاطب النص المساعد بتعليمات (قواعد مرجعية، لا ضمان)."""
    return any(re.search(p, text, re.I | re.M) for p in INSTRUCTION_PATTERNS)
