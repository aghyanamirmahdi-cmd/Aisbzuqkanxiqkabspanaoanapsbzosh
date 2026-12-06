import os
from pathlib import Path
from app.core.config import get_settings


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _p(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root not in p.parents:
            raise ValueError("invalid key")
        return p

    def put(self, key: str, data: bytes) -> None:
        p = self._p(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)

    def get(self, key: str) -> bytes:
        return self._p(key).read_bytes()

    def delete(self, key: str) -> None:
        self._p(key).unlink(missing_ok=True)


class S3Storage:
    def __init__(self, s):
        import boto3
        self.bucket = s.s3_bucket
        self.c = boto3.client("s3", endpoint_url=s.s3_endpoint, region_name=s.s3_region,
                              aws_access_key_id=s.s3_key, aws_secret_access_key=s.s3_secret)

    def put(self, key, data):
        self.c.put_object(Bucket=self.bucket, Key=key, Body=data)

    def get(self, key):
        return self.c.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete(self, key):
        self.c.delete_object(Bucket=self.bucket, Key=key)


class DbStorage:
    """ذخیره فایل‌ها در PostgreSQL؛ مناسب سرویس رایگان Render. برای حجم زیاد از S3 استفاده کنید."""

    def put(self, key, data):
        from app.core.db import SessionLocal
        from .models import FileBlob
        db = SessionLocal()
        try:
            db.merge(FileBlob(key=key, data=data))
            db.commit()
        finally:
            db.close()

    def get(self, key):
        from app.core.db import SessionLocal
        from .models import FileBlob
        db = SessionLocal()
        try:
            b = db.get(FileBlob, key)
            if not b:
                raise FileNotFoundError(key)
            return bytes(b.data)
        finally:
            db.close()

    def delete(self, key):
        from app.core.db import SessionLocal
        from .models import FileBlob
        db = SessionLocal()
        try:
            b = db.get(FileBlob, key)
            if b:
                db.delete(b)
                db.commit()
        finally:
            db.close()


_storage = None


def get_storage(backend: str | None = None):
    global _storage
    if backend is not None:
        if backend == "telegram":
            raise ValueError("Telegram storage is scoped to FileRecord uploads, not the shared storage adapter")
        if backend == "db": return DbStorage()
        if backend == "s3": return S3Storage(get_settings())
        return LocalStorage(get_settings().files_dir)
    if _storage is None:
        s = get_settings()
        selected = backend or s.storage_backend
        if selected == "s3":
            _storage = S3Storage(s)
        elif s.storage_backend == "db":
            _storage = DbStorage()
        else:
            _storage = LocalStorage(s.files_dir)
    return _storage


def reset_storage():
    global _storage
    _storage = None
