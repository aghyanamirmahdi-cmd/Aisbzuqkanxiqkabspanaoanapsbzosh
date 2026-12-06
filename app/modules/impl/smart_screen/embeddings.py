"""ModelManager: بارگذاری lazy و یک‌بارهٔ مدل embedding در هر process، timeout، خطای صریح و آزادسازی.

- E5 (intfloat/multilingual-e5-small) از طریق sentence-transformers؛ پیشوند `query: ` / `passage: ` طبق Model Card.
- SPECTER2 (اختیاری، تجربی): نیازمند transformers + adapters؛ در این مخزن روی مدل واقعی راستی‌آزمایی نشده است.
- lexical_only: هیچ مدلی اجرا نمی‌شود و هیچ embeddingای تولید نمی‌شود.
- هرگز fallback خاموش وجود ندارد: خطا → ModelUnavailable/ModelTimeout (تصمیم fallback با worker و فقط با اجازهٔ صریح است).
مدل هرگز در import یا startup وب دانلود نمی‌شود؛ فقط worker با ensure_loaded() فراخوانی می‌کند."""
import hashlib
import logging
import threading
import time
from array import array
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout

from .config import DEFAULT_E5, DEFAULT_SPECTER2_ADAPTER, DEFAULT_SPECTER2_BASE

log = logging.getLogger("smart_screen.model")
E5_MAX_CHARS = 1800          # ~۴۰۰ توکن؛ E5 حداکثر ۵۱۲ توکن می‌پذیرد
CHUNK_CHARS = 1500
MAX_CHUNKS = 3


class ModelUnavailable(RuntimeError):
    """مدل دانلود/بارگذاری نشد یا وابستگی‌ها نصب نیستند."""


class ModelTimeout(RuntimeError):
    """inference از زمان مجاز بیشتر طول کشید."""


def content_hash(text: str, model_id: str, kind: str = "passage") -> str:
    return hashlib.sha256(f"{kind}\x00{model_id}\x00{text}".encode("utf-8")).hexdigest()


def article_text(a: dict) -> str:
    """متن عنوان+چکیده+کلیدواژه؛ فیلد خالی نادیده گرفته می‌شود."""
    kw = "; ".join(a.get("keywords") or [])
    return "\n".join(x for x in ((a.get("title") or "").strip(), (a.get("abstract") or "").strip(),
                                 ("Keywords: " + kw) if kw else "") if x)


def chunk_text(text: str) -> list[str]:
    """متن بلند → حداکثر MAX_CHUNKS قطعه (روی مرز جمله)؛ embedding قطعات میانگین‌گیری می‌شود."""
    text = text.strip()
    if len(text) <= E5_MAX_CHARS:
        return [text] if text else []
    out, cur = [], ""
    for s in text.replace("\n", " \n ").split(". "):
        if len(cur) + len(s) > CHUNK_CHARS and cur:
            out.append(cur.strip())
            cur = ""
        cur += s + ". "
        if len(out) >= MAX_CHUNKS:
            break
    if cur.strip() and len(out) < MAX_CHUNKS:
        out.append(cur.strip())
    return out[:MAX_CHUNKS]


def to_bytes(vec) -> bytes:
    return array("f", [float(x) for x in vec]).tobytes()


def from_bytes(b: bytes) -> list[float]:
    a = array("f")
    a.frombytes(bytes(b))
    return list(a)


def l2norm(v):
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v] if n > 0 else list(v)


def mean_vec(vs):
    n = len(vs)
    return l2norm([sum(c) / n for c in zip(*vs)])


def cosine(a, b) -> float:
    """بردارها نرمال‌اند؛ با این حال برای ایمنی تقسیم بر نُرم‌ها."""
    try:
        import numpy as np  # اختیاری (همراه sentence-transformers نصب می‌شود)
        a, b = np.asarray(a, dtype="float32"), np.asarray(b, dtype="float32")
        d = float(np.linalg.norm(a) * np.linalg.norm(b))
        return float(a @ b / d) if d else 0.0
    except ImportError:
        d = (sum(x * x for x in a) ** 0.5) * (sum(x * x for x in b) ** 0.5)
        return sum(x * y for x, y in zip(a, b)) / d if d else 0.0


# ───────────── encoder ها ─────────────
class _E5Encoder:
    prefix_query, prefix_passage = "query: ", "passage: "

    def __init__(self, model_id: str, cache_dir: str):
        try:
            from sentence_transformers import SentenceTransformer
        except Exception as e:  # ImportError یا خطای وابستگی torch
            raise ModelUnavailable("کتابخانهٔ sentence-transformers نصب نیست یا بارگذاری نشد") from e
        try:
            self.model = SentenceTransformer(model_id, cache_folder=cache_dir, device="cpu")
        except Exception as e:
            raise ModelUnavailable(f"دانلود/بارگذاری مدل «{model_id}» ناموفق بود ({type(e).__name__})") from e
        self.model_id = model_id
        self.dim = int(self.model.get_sentence_embedding_dimension())
        cfg = getattr(getattr(self.model[0], "auto_model", None), "config", None)
        self.version = str(getattr(cfg, "_commit_hash", None) or "unknown")

    def encode(self, texts: list[str], kind: str, batch_size: int):
        pre = self.prefix_query if kind == "query" else self.prefix_passage
        arr = self.model.encode([pre + t for t in texts], batch_size=batch_size, normalize_embeddings=True,
                                show_progress_bar=False)
        return [list(map(float, row)) for row in arr]


class _Specter2Encoder:
    """تجربی: base + adapter retrieval (allenai/specter2). متن: title [SEP] abstract؛ بردار = توکن CLS."""

    def __init__(self, model_id: str, cache_dir: str):
        try:
            import torch
            from adapters import AutoAdapterModel
            from transformers import AutoTokenizer
        except Exception as e:
            raise ModelUnavailable("برای SPECTER2 باید transformers و adapters نصب باشد") from e
        try:
            base = model_id if "specter2" in model_id else DEFAULT_SPECTER2_BASE
            self.tok = AutoTokenizer.from_pretrained(base, cache_dir=cache_dir)
            self.model = AutoAdapterModel.from_pretrained(base, cache_dir=cache_dir)
            self.model.load_adapter(DEFAULT_SPECTER2_ADAPTER, source="hf", load_as="specter2", set_active=True)
            self.model.eval()
        except Exception as e:
            raise ModelUnavailable(f"بارگذاری SPECTER2 ناموفق بود ({type(e).__name__})") from e
        self.torch, self.model_id, self.dim = torch, base, int(self.model.config.hidden_size)
        self.version = str(getattr(self.model.config, "_commit_hash", None) or "unknown")

    def encode(self, texts: list[str], kind: str, batch_size: int):
        out = []
        for i in range(0, len(texts), batch_size):
            batch = [t.replace("\n", self.tok.sep_token, 1) for t in texts[i:i + batch_size]]
            inp = self.tok(batch, padding=True, truncation=True, return_tensors="pt", max_length=512)
            with self.torch.no_grad():
                emb = self.model(**inp).last_hidden_state[:, 0, :]
            emb = self.torch.nn.functional.normalize(emb, dim=-1)
            out += [list(map(float, r)) for r in emb.tolist()]
        return out


def default_loader(backend: str, model_id: str, cache_dir: str):
    if backend == "e5_local":
        return _E5Encoder(model_id or DEFAULT_E5, cache_dir)
    if backend == "specter2_local":
        return _Specter2Encoder(model_id or DEFAULT_SPECTER2_BASE, cache_dir)
    raise ModelUnavailable(f"backend «{backend}» مدلی بارگذاری نمی‌کند")


class ModelManager:
    """singleton سطح process برای هر (backend, model). loader تزریق‌پذیر است (فقط برای تست واحد)."""
    _instances: dict[tuple, "ModelManager"] = {}
    _glock = threading.Lock()

    @classmethod
    def get(cls, backend: str, model_id: str, cache_dir: str, timeout: int = 300, batch_size: int = 16, loader=None,
            load_timeout: int | None = None):
        key = (backend, model_id, cache_dir)
        with cls._glock:
            m = cls._instances.get(key)
            if m is None or (loader is not None and m._loader is not loader):
                m = cls._instances[key] = cls(backend, model_id, cache_dir, timeout, batch_size, loader, load_timeout)
            m.timeout, m.batch_size = timeout, batch_size
            if load_timeout:
                m.load_timeout = load_timeout
            return m

    @classmethod
    def reset_all(cls):
        with cls._glock:
            for m in cls._instances.values():
                m.release()
            cls._instances.clear()

    def __init__(self, backend, model_id, cache_dir, timeout=300, batch_size=16, loader=None, load_timeout=None):
        self.backend, self.model_id, self.cache_dir = backend, model_id, cache_dir
        self.timeout, self.batch_size = timeout, batch_size
        self.load_timeout = load_timeout or timeout      # دانلود اولیهٔ مدل می‌تواند طولانی‌تر از inference باشد
        self._loader = loader or default_loader
        self._enc = None
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ss-infer")
        self.load_seconds: float | None = None
        self.last_error: str | None = None
        self.loads = 0

    @property
    def loaded(self) -> bool:
        return self._enc is not None

    def info(self) -> dict:
        e = self._enc
        return {"backend": self.backend, "model_id": self.model_id, "model_version": getattr(e, "version", None),
                "loaded": e is not None, "dim": getattr(e, "dim", None), "load_seconds": self.load_seconds,
                "last_error": self.last_error, "inference": "sentence-transformers/cpu" if self.backend == "e5_local"
                else "transformers+adapters/cpu" if self.backend == "specter2_local" else "none"}

    def ensure_loaded(self):
        if self.backend == "lexical_only":
            raise ModelUnavailable("backend lexical_only مدلی ندارد")
        if self._enc is not None:
            return self._enc
        with self._lock:
            if self._enc is None:
                t0 = time.monotonic()
                try:
                    fut = self._pool.submit(self._loader, self.backend, self.model_id, self.cache_dir)
                    self._enc = fut.result(timeout=self.load_timeout)
                except FutTimeout:
                    self.last_error = "timeout در بارگذاری مدل"
                    raise ModelTimeout("بارگذاری مدل از زمان مجاز بیشتر شد")
                except ModelUnavailable as e:
                    self.last_error = str(e)
                    raise
                except Exception as e:
                    self.last_error = f"{type(e).__name__}"
                    raise ModelUnavailable(f"بارگذاری مدل ناموفق بود ({type(e).__name__})") from e
                self.load_seconds = round(time.monotonic() - t0, 2)
                self.loads += 1
                log.info("model loaded: %s in %.1fs", self.model_id, self.load_seconds)
        return self._enc

    def _run(self, texts: list[str], kind: str) -> list[list[float]]:
        enc = self.ensure_loaded()
        if not texts:
            return []
        try:
            fut = self._pool.submit(enc.encode, texts, kind, self.batch_size)
            vecs = fut.result(timeout=self.timeout)
        except FutTimeout:
            self.last_error = "timeout در inference"
            raise ModelTimeout("inference از زمان مجاز بیشتر شد")
        except Exception as e:
            self.last_error = type(e).__name__
            raise ModelUnavailable(f"خطا در inference ({type(e).__name__})") from e
        if len(vecs) != len(texts) or any(not v for v in vecs):
            raise ModelUnavailable("خروجی مدل نامعتبر/تهی است")
        return vecs

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        return [l2norm(v) for v in self._run([t[:E5_MAX_CHARS] for t in texts], "query")]

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        """هر متن بلند به حداکثر ۳ قطعه شکسته و میانگین نرمال‌شدهٔ قطعات برگردانده می‌شود."""
        chunks, owner = [], []
        for i, t in enumerate(texts):
            cs = chunk_text(t) or [""]
            for c in cs:
                chunks.append(c)
                owner.append(i)
        vecs = self._run(chunks, "passage")
        per: dict[int, list] = {}
        for o, v in zip(owner, vecs):
            per.setdefault(o, []).append(v)
        return [mean_vec(per[i]) if len(per[i]) > 1 else l2norm(per[i][0]) for i in range(len(texts))]

    def release(self):
        with self._lock:
            self._enc = None
        try:
            import gc
            gc.collect()
        except Exception:
            pass
