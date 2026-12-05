import re
from typing import Literal
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from app.modules.access import require_module
from app.users.models import User

router = APIRouter(prefix="/api/m/tools", tags=["tools"])
FA, AR, EN = "۰۱۲۳۴۵۶۷۸۹", "٠١٢٣٤٥٦٧٨٩", "0123456789"


class TextIn(BaseModel):
    op: Literal["stats", "to_english_digits", "to_persian_digits", "clean_whitespace"]
    text: str = Field(max_length=100_000)


@router.post("/text")
def text_op(body: TextIn, user: User = Depends(require_module("tools"))):
    t = body.text
    if body.op == "stats":
        words = re.findall(r"\w+", t, flags=re.UNICODE)
        return dict(chars=len(t), chars_no_space=len(re.sub(r"\s", "", t)), words=len(words),
                    lines=len(t.splitlines()) if t else 0)
    if body.op == "to_english_digits":
        return dict(result=t.translate(str.maketrans(FA + AR, EN * 2)))
    if body.op == "to_persian_digits":
        return dict(result=t.translate(str.maketrans(EN, FA)))
    return dict(result=re.sub(r"[ \t\u200c]*\n[ \t]*", "\n", re.sub(r"[ \t]+", " ", t)).strip())
