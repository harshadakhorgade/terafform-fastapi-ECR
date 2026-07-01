# app-patch/s3_storage.py
# ─────────────────────────────────────────────────────────────────────────────
# Drop this file into your backend/app/ directory.
# Replace any local file-save logic with: upload_selfie(file, filename)
# It reads AWS config from .env automatically.
# ─────────────────────────────────────────────────────────────────────────────

import os
import boto3
from botocore.exceptions import ClientError
from fastapi import UploadFile

S3_BUCKET   = os.getenv("S3_BUCKET_NAME")
S3_BASE_URL = os.getenv("S3_BASE_URL")
AWS_REGION  = os.getenv("AWS_REGION", "ap-south-1")

# EC2 uses IAM role – no keys needed!
s3_client = boto3.client("s3", region_name=AWS_REGION)


async def upload_selfie(file: UploadFile, filename: str) -> str:
    """
    Upload a selfie image to S3.
    Returns the public URL of the uploaded image.

    Usage in your route:
        url = await upload_selfie(file, f"selfies/{farmer_id}.jpg")
    """
    key = f"selfies/{filename}"

    contents = await file.read()

    s3_client.put_object(
        Bucket=S3_BUCKET,
        Key=key,
        Body=contents,
        ContentType=file.content_type or "image/jpeg",
    )

    public_url = f"{S3_BASE_URL}/{key}"
    return public_url


def get_selfie_url(filename: str) -> str:
    """Get the public S3 URL for a selfie by filename."""
    return f"{S3_BASE_URL}/selfies/{filename}"


def delete_selfie(filename: str) -> bool:
    """Delete a selfie from S3. Returns True on success."""
    try:
        s3_client.delete_object(Bucket=S3_BUCKET, Key=f"selfies/{filename}")
        return True
    except ClientError:
        return False
