"""Private object storage abstraction and MinIO implementation."""

from io import BytesIO
from typing import Protocol
from uuid import UUID, uuid4

from minio import Minio
from minio.error import S3Error

from app.core.config import Settings


class ObjectStorageError(RuntimeError):
    """Raised when object storage operations fail."""


class ObjectNotFoundError(ObjectStorageError):
    """Raised when an expected object key does not exist in storage."""


class ObjectStorageProtocol(Protocol):
    """Interface for private document binary storage."""

    def build_object_key(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        document_id: UUID,
        version_number: int,
    ) -> str: ...

    def put_object(
        self, *, object_key: str, data: bytes, content_type: str
    ) -> None: ...

    def get_object(self, *, object_key: str) -> bytes: ...

    def get_object(self, *, object_key: str) -> bytes:
        response = None
        try:
            response = self._client.get_object(
                bucket_name=self._bucket,
                object_name=object_key,
            )
            return response.read()
        except S3Error as exc:
            if exc.code in {"NoSuchKey", "NoSuchBucket"}:
                raise ObjectNotFoundError("Document object was not found") from exc
            raise ObjectStorageError("Failed to read document object") from exc
        except Exception as exc:
            raise ObjectStorageError("Object storage unavailable") from exc
        finally:
            if response is not None:
                response.close()
                response.release_conn()

    def delete_object(self, *, object_key: str) -> None: ...

    def health_check(self) -> bool: ...


class MinioObjectStorage:
    """MinIO S3-compatible private bucket storage adapter."""

    def __init__(self, settings: Settings) -> None:
        if (
            settings.MINIO_ROOT_PASSWORD is None
            or not settings.MINIO_ROOT_PASSWORD.get_secret_value()
        ):
            raise ValueError("MINIO_ROOT_PASSWORD is not configured.")
        self._bucket = settings.MINIO_BUCKET
        self._client = Minio(
            endpoint=settings.MINIO_ENDPOINT,
            access_key=settings.MINIO_ROOT_USER,
            secret_key=settings.MINIO_ROOT_PASSWORD.get_secret_value(),
            secure=settings.MINIO_SECURE,
        )

    def build_object_key(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        document_id: UUID,
        version_number: int,
    ) -> str:
        """Generate a server-side object path independent of client filenames."""
        return (
            f"tenants/{hospital_id}/patients/{patient_id}/"
            f"documents/{document_id}/v{version_number}/{uuid4()}.pdf"
        )

    def _ensure_private_bucket(self) -> None:
        if not self._client.bucket_exists(self._bucket):
            self._client.make_bucket(self._bucket)

    def put_object(
        self, *, object_key: str, data: bytes, content_type: str
    ) -> None:
        try:
            self._ensure_private_bucket()
            self._client.put_object(
                bucket_name=self._bucket,
                object_name=object_key,
                data=BytesIO(data),
                length=len(data),
                content_type=content_type,
            )
        except S3Error as exc:
            raise ObjectStorageError("Failed to store document object") from exc
        except Exception as exc:
            raise ObjectStorageError("Object storage unavailable") from exc

    def get_object(self, *, object_key: str) -> bytes:
        response = None
        try:
            response = self._client.get_object(
                bucket_name=self._bucket,
                object_name=object_key,
            )
            return response.read()
        except S3Error as exc:
            if exc.code in {"NoSuchKey", "NoSuchBucket"}:
                raise ObjectNotFoundError("Document object was not found") from exc
            raise ObjectStorageError("Failed to read document object") from exc
        except Exception as exc:
            raise ObjectStorageError("Object storage unavailable") from exc
        finally:
            if response is not None:
                response.close()
                response.release_conn()

    def delete_object(self, *, object_key: str) -> None:
        try:
            self._client.remove_object(bucket_name=self._bucket, object_name=object_key)
        except Exception:
            pass

    def health_check(self) -> bool:
        try:
            self._client.list_buckets()
            return True
        except Exception:
            return False
