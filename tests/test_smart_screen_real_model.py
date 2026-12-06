"""تست integration با مدل واقعی multilingual-e5-small (بدون mock).
فقط وقتی اجرا می‌شود که sentence-transformers نصب باشد و مدل از Hugging Face قابل دریافت باشد
(یا SMART_SCREEN_MODEL_CACHE_DIR از قبل حاوی مدل باشد). در غیر این صورت SKIP می‌شود، نه PASS.
اجرا:  SMART_SCREEN_RUN_REAL_MODEL=1 pytest tests/test_smart_screen_real_model.py -s"""
import os

import pytest

pytest.importorskip("sentence_transformers")
if os.environ.get("SMART_SCREEN_RUN_REAL_MODEL") != "1":
    pytest.skip("SMART_SCREEN_RUN_REAL_MODEL=1 تنظیم نشده است", allow_module_level=True)

from app.modules.impl.smart_screen import embeddings as E
from app.modules.impl.smart_screen.config import DEFAULT_E5

TEXTS = {
    "relevant": "Metformin and HbA1c in adults with type 2 diabetes\nWe randomized 240 adults with type 2 diabetes to metformin or placebo and measured glycemic control.",
    "unrelated": "Soil microbial diversity in alpine meadows\nWe sequenced bacterial communities in soil cores across elevation gradients.",
}


def test_real_e5_embeds_and_ranks():
    mm = E.ModelManager("e5_local", DEFAULT_E5, os.environ.get("SMART_SCREEN_MODEL_CACHE_DIR") or "./data/models", timeout=600, load_timeout=1800)
    q = mm.embed_queries(["Does metformin improve glycemic control in adults with type 2 diabetes?"])[0]
    rel, unr = mm.embed_passages([TEXTS["relevant"], TEXTS["unrelated"]])
    info = mm.info()
    assert info["loaded"] and info["dim"] == 384 and len(q) == 384 and any(abs(x) > 0 for x in rel)
    s_rel, s_unr = E.cosine(q, rel), E.cosine(q, unr)
    print("model", info, "cos relevant=%.3f unrelated=%.3f" % (s_rel, s_unr))
    assert s_rel > s_unr            # sanity check؛ ارزیابی علمی نیست
