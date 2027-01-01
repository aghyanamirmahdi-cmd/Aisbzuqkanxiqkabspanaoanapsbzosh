"""تبدیل گفتار به متن با سرویس سازگار با OpenAI (مسیر audio/transcriptions)."""
import json
import urllib.error
import urllib.request
import uuid

MODEL = "whisper-1"


def _post(request):
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


def text(key, url, model, data, post=_post, name="clip.mp3", mime="audio/mpeg") -> str:
    """data: بایت‌های صوت. خطای HTTP به فراخواننده می‌رسد."""
    mark = uuid.uuid4().hex
    body = (f'--{mark}\r\nContent-Disposition: form-data; name="model"\r\n\r\n{model}\r\n'
            f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f"Content-Type: {mime}\r\n\r\n").encode() + data + f"\r\n--{mark}--\r\n".encode()
    request = urllib.request.Request(url.rstrip("/") + "/audio/transcriptions", body, {
        "Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={mark}"})
    return str(post(request).get("text") or "").strip()


def unavailable(error) -> bool:
    """مشکل از خود سرویس است (نه این فایل): کلید، سهمیه، مدل یا شبکه."""
    if isinstance(error, urllib.error.HTTPError):
        return error.code in (401, 402, 403, 404, 429) or error.code >= 500
    return isinstance(error, (urllib.error.URLError, ConnectionError, TimeoutError))
