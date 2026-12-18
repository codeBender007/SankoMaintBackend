import base64
import binascii
import logging
import os
import re
from typing import Optional

from dotenv import dotenv_values

from app.core.config import ENV_FILE, settings

logger = logging.getLogger(__name__)

_DATA_URL_IMAGE_RE = re.compile(
    r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.+)$",
    re.DOTALL | re.IGNORECASE,
)

_MIME_TO_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/bmp": "bmp",
}


class CloudinaryConfigurationError(RuntimeError):
    """Raised when Cloudinary credentials are missing or invalid."""


class CloudinaryUploadError(RuntimeError):
    """Raised when Cloudinary image upload fails."""


def _resolve_cloudinary_credentials() -> tuple[str, str, str]:
    """Read Cloudinary credentials from Settings, with fallback to os.environ and .env."""
    cloud_name = (settings.CLOUDINARY_CLOUD_NAME or "").strip()
    api_key = (settings.CLOUDINARY_API_KEY or "").strip()
    api_secret = (settings.CLOUDINARY_API_SECRET or "").strip()

    if not (cloud_name and api_key and api_secret):
        cloud_name = cloud_name or os.environ.get("CLOUDINARY_CLOUD_NAME", "").strip()
        api_key = api_key or os.environ.get("CLOUDINARY_API_KEY", "").strip()
        api_secret = api_secret or os.environ.get("CLOUDINARY_API_SECRET", "").strip()

    if not (cloud_name and api_key and api_secret) and ENV_FILE.exists():
        env_vals = dotenv_values(ENV_FILE)
        cloud_name = cloud_name or str(env_vals.get("CLOUDINARY_CLOUD_NAME") or "").strip()
        api_key = api_key or str(env_vals.get("CLOUDINARY_API_KEY") or "").strip()
        api_secret = api_secret or str(env_vals.get("CLOUDINARY_API_SECRET") or "").strip()

    return cloud_name, api_key, api_secret


def _configure_cloudinary():
    try:
        import cloudinary
        import cloudinary.uploader
    except ImportError as exc:
        raise CloudinaryConfigurationError(
            "Cloudinary SDK is not installed on the server. Install 'cloudinary' from requirements.txt."
        ) from exc

    cloud_name, api_key, api_secret = _resolve_cloudinary_credentials()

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


def is_base64_image_data_url(value: Optional[str]) -> bool:
    if not value or not isinstance(value, str):
        return False
    return bool(_DATA_URL_IMAGE_RE.match(value.strip()))


def decode_base64_image_data_url(
    data_url: str,
    *,
    max_bytes: int = 10 * 1024 * 1024,
) -> tuple[bytes, str]:
    """Decode a `data:image/...;base64,...` string and return (image_bytes, filename)."""
    match = _DATA_URL_IMAGE_RE.match((data_url or "").strip())
    if not match:
        raise ValueError("Invalid image data URL format. Expected 'data:image/<type>;base64,...'.")

    mime_type = match.group(1).lower()
    b64_payload = re.sub(r"\s+", "", match.group(2))
    try:
        image_bytes = base64.b64decode(b64_payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid base64 image payload.") from exc

    if not image_bytes:
        raise ValueError("Decoded image payload is empty.")
    if len(image_bytes) > max_bytes:
        raise ValueError("Image file exceeds maximum allowed size of 10 MB.")

    ext = _MIME_TO_EXT.get(mime_type, "png")
    return image_bytes, f"rca_problem_photo.{ext}"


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
        logger.error("Cloudinary upload failed: %s", msg)
        lowered = msg.lower()
        if any(
            tok in lowered
            for tok in (
                "invalid api key",
                "invalid signature",
                "must supply api_key",
                "cloud_name",
                "unauthorized",
                "401",
            )
        ):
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
    logger.info("Cloudinary upload succeeded: public_id=%s", public_id)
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
