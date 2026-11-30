"""הגדרות מערכת: שנות לימוד / מסלולים, וקישור לתקנון המחסן."""
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db
from auth import get_current_user, require_admin
from services import log_activity
import models
import schemas

router = APIRouter(tags=["settings"])


def _get(db: Session, key: str):
    s = db.query(models.Setting).filter(models.Setting.key == key).first()
    return s.value if s else None


@router.get("/settings")
def get_settings(db: Session = Depends(get_db), current_user: models.User = Depends(get_current_user)):
    return {"terms_url": _get(db, "terms_url")}


@router.put("/settings")
def update_settings(payload: schemas.SettingsIn, db: Session = Depends(get_db),
                    current_user: models.User = Depends(require_admin)):
    if payload.terms_url is not None:
        url = payload.terms_url.strip()
        if url and not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
        s = db.query(models.Setting).filter(models.Setting.key == "terms_url").first()
        if s:
            s.value = url or None
        else:
            db.add(models.Setting(key="terms_url", value=url or None))
    db.commit()
    return {"terms_url": _get(db, "terms_url")}


# ---------- שנות לימוד / מסלולים ----------
@router.get("/study-years", response_model=List[schemas.StudyYearOut])
def list_years(db: Session = Depends(get_db), current_user: models.User = Depends(get_current_user)):
    return db.query(models.StudyYear).order_by(models.StudyYear.sort_order, models.StudyYear.id).all()


@router.post("/study-years", response_model=schemas.StudyYearOut)
def create_year(payload: schemas.StudyYearIn, db: Session = Depends(get_db),
                current_user: models.User = Depends(require_admin)):
    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="יש לתת שם")
    if db.query(models.StudyYear).filter(models.StudyYear.name == name).first():
        raise HTTPException(status_code=409, detail=f"'{name}' כבר קיים")
    max_sort = max([y.sort_order or 0 for y in db.query(models.StudyYear).all()] or [0])
    y = models.StudyYear(name=name, sort_order=payload.sort_order if payload.sort_order is not None else max_sort + 1, active=True)
    db.add(y)
    db.flush()
    log_activity(db, user_id=current_user.id, action="settings.year_added", entity_type="settings",
                 description=f"{current_user.name} הוסיף שנה/מסלול '{name}'")
    db.commit()
    db.refresh(y)
    return y


@router.put("/study-years/{year_id}", response_model=schemas.StudyYearOut)
def update_year(year_id: int, payload: schemas.StudyYearIn, db: Session = Depends(get_db),
                current_user: models.User = Depends(require_admin)):
    y = db.query(models.StudyYear).get(year_id)
    if not y:
        raise HTTPException(status_code=404, detail="לא נמצא")
    if payload.name and payload.name.strip():
        y.name = payload.name.strip()
    if payload.sort_order is not None:
        y.sort_order = payload.sort_order
    if payload.active is not None:
        y.active = payload.active
    db.commit()
    db.refresh(y)
    return y
