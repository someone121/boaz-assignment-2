"""Frontend runtime configuration: the phone address used in QR codes (PUBLIC_BASE_URL)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User
from app.schemas import PublicBaseUrlUpdate
from app.services.public_url import candidates, get_public_base_url, set_public_base_url

router = APIRouter(prefix="/api/config", tags=["Core"])


@router.get("")
def get_public_config(db: Session = Depends(get_db)) -> dict:
    """The phone address for QR codes, the detected LAN candidates, and demo mode."""
    return {
        "public_base_url": get_public_base_url(db),
        "candidates": candidates(db),
        "demo_mode": settings.DEMO_MODE,
    }


@router.post("/public-base-url")
def update_public_base_url(payload: PublicBaseUrlUpdate, db: Session = Depends(get_db)) -> dict:
    """Lecturer only: choose the phone address (http(s)://host[:port]); "" returns to PUBLIC_BASE_URL."""
    user = db.get(User, payload.user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unknown user.")
    if user.role != "lecturer":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only a lecturer can change the phone address.")
    try:
        effective = set_public_base_url(db, payload.url)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"public_base_url": effective, "candidates": candidates(db), "demo_mode": settings.DEMO_MODE}
