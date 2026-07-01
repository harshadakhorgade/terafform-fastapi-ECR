from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, status, Form, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
import os
import json
from typing import List
from pydantic import ValidationError

from app.models import FarmerRegistrationRequest, FarmerRegistrationResponse, CropTypeEnum, CropResponse, FarmerDetailsResponse
from app.services.database import (
    init_db,
    save_or_update_farmer,
    get_db_connection,
    generate_unique_farmer_id,
    get_all_crops,
    get_farmer_by_mobile
)
from app.s3_storage import upload_selfie, delete_selfie   # ← NEW


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield                                                  # ← removed local uploads dir (S3 now)


app = FastAPI(
    title="Farmer Registration API",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],                                   # ← allow all origins (testing)
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def health_check():
    return {"status": "healthy", "message": "Farmer Registration API running"}


@app.post(
    "/api/farmers/register",
    response_model=FarmerRegistrationResponse,
    status_code=status.HTTP_200_OK
)
async def register_farmer(
    farmer_name: str = Form(...),
    mobile_number: str = Form(...),
    crop_type: CropTypeEnum = Form(...),
    crop_ids: List[str] = Form(...),
    latitude: float = Form(...),
    longitude: float = Form(...),
    selfie: UploadFile = File(...)
):
    # 1. Parse crop_ids
    parsed_crop_ids = []
    try:
        for x in crop_ids:
            if "," in x:
                parsed_crop_ids.extend([int(i.strip()) for i in x.split(",") if i.strip()])
            elif x.startswith("[") and x.endswith("]"):
                items = json.loads(x)
                parsed_crop_ids.extend([int(i) for i in items] if isinstance(items, list) else [int(items)])
            else:
                if x.strip():
                    parsed_crop_ids.append(int(x.strip()))
    except (ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=422, detail=[{"loc": ["body", "crop_ids"], "msg": "crop_ids must be integers", "type": "type_error"}])

    # 2. Validate with Pydantic
    try:
        FarmerRegistrationRequest(
            farmer_name=farmer_name, mobile_number=mobile_number,
            crop_type=crop_type, crop_ids=parsed_crop_ids,
            selfie_path="placeholder", latitude=latitude, longitude=longitude
        )
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=e.errors())

    # 3. Validate file type & size
    ext = os.path.splitext(selfie.filename)[1].lower()
    if ext not in [".jpg", ".jpeg", ".png"]:
        raise HTTPException(status_code=400, detail="Only JPG and PNG allowed.")

    try:
        selfie.file.seek(0, 2)
        size = selfie.file.tell()
        selfie.file.seek(0)
        if size > 5 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="File size exceeds 5MB.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to check file size: {e}")

    ALLOWED_MIME = {"image/jpeg", "image/jpg", "image/png", "image/pjpeg", "application/octet-stream"}
    if selfie.content_type not in ALLOWED_MIME:
        raise HTTPException(status_code=400, detail=f"Unsupported media type '{selfie.content_type}'.")

    # 4. Check if farmer exists (get ID + old selfie path)
    farmer_id = None
    old_selfie_path = None
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id, selfie_path FROM farmers WHERE mobile_number = %s", (mobile_number,))  # ← %s
        row = cursor.fetchone()
        if row:
            farmer_id = row["id"]
            old_selfie_path = row["selfie_path"]
        else:
            farmer_id = generate_unique_farmer_id(cursor)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database check error: {e}")
    finally:
        conn.close()

    # 5. Upload selfie to S3                              # ← replaces local file save
    filename = f"{farmer_id}{ext}"
    try:
        s3_url = await upload_selfie(selfie, filename)    # returns full https://... URL
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to upload selfie: {e}")

    # Delete old selfie from S3 if it exists
    if old_selfie_path and old_selfie_path != s3_url:
        old_filename = old_selfie_path.split("/")[-1]
        delete_selfie(old_filename)                       # silent – won't crash if missing

    # 6. Save to DB
    try:
        request_payload = FarmerRegistrationRequest(
            farmer_name=farmer_name, mobile_number=mobile_number,
            crop_type=crop_type, crop_ids=parsed_crop_ids,
            selfie_path=s3_url,                           # ← full S3 URL stored now
            latitude=latitude, longitude=longitude
        )
        saved_id = save_or_update_farmer(request_payload, farmer_id=farmer_id)
        return FarmerRegistrationResponse(
            message="Farmer registration successful",
            farmer_id=saved_id,
            mobile_number=mobile_number
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get("/api/crops", response_model=List[CropResponse], status_code=200)
def fetch_crops():
    try:
        return get_all_crops()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")


@app.get(
    "/api/farmers/mobile/{mobile_number}",
    response_model=FarmerDetailsResponse,
    status_code=200,
)
def get_farmer_by_mobile_number(mobile_number: str):
    if not mobile_number.isdigit() or len(mobile_number) != 10:
        raise HTTPException(status_code=422, detail="mobile_number must be 10 digits.")
    try:
        farmer = get_farmer_by_mobile(mobile_number)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")
    if farmer is None:
        raise HTTPException(status_code=404, detail=f"No farmer found with mobile {mobile_number}.")
    return farmer