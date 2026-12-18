import logging
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)


class CloudinaryConfigurationError(RuntimeError):
    """Raised when Cloudinary credentials are missing or invalid."""


class CloudinaryUploadError(RuntimeError):
    """Raised when Cloudinary image upload fails."""


def _configure_cloudinary():
    try:
        import cloudinary
        import cloudinary.uploader
    except ImportError as exc:
        raise CloudinaryConfigurationError(
            "Cloudinary SDK is not installed on the server. Install 'cloudinary' from requirements.txt."
        ) from exc

    cloud_name = (settings.CLOUDINARY_CLOUD_NAME or "").strip()
    api_key = (settings.CLOUDINARY_API_KEY or "").strip()
    api_secret = (settings.CLOUDINARY_API_SECRET or "").strip()

    if not cloud_name or not api_key or not api_secret:
        raise CloudinaryConfigurationError(
            "Cloudinary credentials are not configured. Set CLOUDINARY_CLOUD_NAME, "
            "CLOUDINARY_API_KEY, and CLOUDINARY_API_SECRET in the backend .env file."
        )

    cloudinary.config(
        cloud_name=cloud_name,
        api_key=api_key,
        api_secret=api_secret,
        secure=True,
    )
    return cloudinary.uploader


def upload_rca_image(
    file_bytes: bytes,
    filename: Optional[str] = None,
    folder: str = "sanko_rca",
) -> tuple[str, str]:
    """Upload an RCA problem sketch/photo to Cloudinary and return (secure_url, public_id)."""
    if not file_bytes:
        raise CloudinaryUploadError("Uploaded image file is empty.")

    uploader = _configure_cloudinary()
    try:
        upload_kwargs = {
            "folder": folder,
            "resource_type": "image",
        }
        if filename:
            upload_kwargs["filename_override"] = filename
        result = uploader.upload(file_bytes, **upload_kwargs)
    except CloudinaryConfigurationError:
        raise
    except Exception as exc:
        msg = str(exc)
        lowered = msg.lower()
        if any(tok in lowered for tok in ("invalid api key", "invalid signature", "must supply api_key", "cloud_name", "unauthorized", "401")):
            raise CloudinaryConfigurationError(
                f"Invalid Cloudinary credentials or configuration: {msg}"
            ) from exc
        raise CloudinaryUploadError(f"Failed to upload image to Cloudinary: {msg}") from exc

    secure_url = result.get("secure_url") or result.get("url")
    public_id = result.get("public_id")
    if not secure_url or not public_id:
        raise CloudinaryUploadError(
            "Cloudinary upload did not return secure_url and public_id."
        )
    return str(secure_url), str(public_id)


def delete_rca_image(public_id: Optional[str]) -> bool:
    """Best-effort delete of a previous Cloudinary image asset by public_id."""
    cleaned = (public_id or "").strip()
    if not cleaned:
        return False

    try:
        uploader = _configure_cloudinary()
        response = uploader.destroy(cleaned, resource_type="image", invalidate=True)
        return response.get("result") in {"ok", "not found"}
    except Exception as exc:
        logger.warning(
            "Failed to delete previous Cloudinary asset '%s': %s",
            cleaned,
            exc,
        )
        return False
