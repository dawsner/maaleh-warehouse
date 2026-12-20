"""Orders router — הארכיטקטורה החדשה למודל ההזמנה.
הזמנה = יחידה אחת שמכילה מספר פריטים (ערכות ו/או ציוד בודד).
ניתן לעריכה חיה ע"י סטודנט ומנהל עד שהמנהל סוגר אותה במפורש.
"""
import re
import json
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload
from typing import Optional, List
from datetime import datetime, timezone
from database import get_db
from auth import get_current_user, require_admin
from services import log_activity, notify
import models
import schemas

router = APIRouter(prefix="/orders", tags=["orders"])


# --- סטטוסים — מחזור החיים החדש ---
# draft        — סטודנט עורך, לא הוגש למחסן
# pending      — נשלח למחסן, בטיפול ('בטיפול')
# ready        — מוכן לאיסוף, מחכה לסטודנט
# checked_out  — סטודנט חתם ולקח את הציוד
# returned     — מחסן סימן שהציוד הוחזר (חלקי או מלא)
# closed       — סגור סופית
# cancelled / rejected — מסלולי הפסקה
ALL_STATUSES = {"draft", "pending", "ready", "checked_out", "returned", "closed", "cancelled", "rejected"}
EDITABLE_STATUSES = {"draft", "pending", "ready", "checked_out", "returned"}  # אפשר לערוך פריטים/הערות
FINAL_STATUSES = {"closed", "cancelled", "rejected"}
# חוסם מלאי בטווח התאריכים (reservations): pending+ready=full requested, checked_out+returned=issued-returned
RESERVES_FULL_STATUSES = {"pending", "ready"}
RESERVES_ISSUED_STATUSES = {"checked_out"}  # 'returned' הוסר — quantity_returned לבדו מספיק


def _parse_crew(raw):
    if not raw:
        return None
    try:
        return json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return None


def _serialize_crew(crew_list):
    if crew_list is None:
        return None
    if isinstance(crew_list, str):
        return crew_list
    return json.dumps([m.model_dump() if hasattr(m, 'model_dump') else m for m in crew_list], ensure_ascii=False)


def _naive(dt: Optional[datetime]) -> Optional[datetime]:
    """תאריכים במסד נשמרים כ-UTC בלי אזור זמן. הדפדפן שולח ISO עם Z —
    ממירים ל-UTC נאיבי כדי שהשוואות לא יקרסו (offset-naive vs offset-aware)."""
    if dt is not None and dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _overlaps(order: models.Order, start: datetime, end: datetime, now: datetime) -> bool:
    start, end = _naive(start), _naive(end)
    o_start = order.loan_date or order.requested_at or now
    o_end = order.due_date or o_start
    return start <= o_end and end >= o_start


def _blocked_units(it: models.OrderItem) -> int:
    """כמה יחידות שורת הזמנה תופסת לפי הסטטוס.
    - pending/ready: הגדול מבין המבוקש וה"יצא" (מנהל יכול להוסיף שורה עם הוזמן=0 ויצא>0)
    - checked_out: quantity_issued (או המבוקש אם עוד לא סומן — falsy תופס None וגם 0) פחות מה שחזר
    """
    st = it.order.status
    q = it.quantity if it.quantity is not None else 1
    if st in RESERVES_FULL_STATUSES:
        return max(q, it.quantity_issued or 0)
    if st in RESERVES_ISSUED_STATUSES:
        returned = it.quantity_returned or 0
        base = it.quantity_issued if it.quantity_issued else q
        return max(0, base - returned)
    return 0


def _kit_reserved_units(equipment_id: int, db: Session) -> int:
    """כמה יחידות מהפריט שמורות לערכות פעילות (כל ערכה = ערכה פיזית אחת)."""
    rows = db.query(models.KitItem.quantity_needed).join(models.Kit, models.KitItem.kit_id == models.Kit.id).filter(
        models.KitItem.equipment_id == equipment_id,
        models.Kit.active == True,
    ).all()
    return sum((q or 1) for (q,) in rows)


def _units(status: str, q, issued, returned) -> int:
    """כמו _blocked_units אבל על ערכים גולמיים (לחישוב מרוכז)."""
    q = q if q is not None else 1
    if status in RESERVES_FULL_STATUSES:
        return max(q, issued or 0)
    if status in RESERVES_ISSUED_STATUSES:
        base = issued if issued else q
        return max(0, base - (returned or 0))
    return 0


_EMPTY_POOL = {"total": 0, "in_kits": 0, "reserved": 0, "checked_out": 0, "available": 0, "kit_side_available": 0}


def _availability_snapshot(
    db: Session,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    exclude_order_item_id: Optional[int] = None,
    exclude_order_id: Optional[int] = None,
    eq_ids=None,
    kit_ids=None,
) -> dict:
    """חישוב זמינות מרוכז — מעט שאילתות לכל המלאי (במקום כמה שאילתות לכל פריט).
    מחזיר {"eq": {id: pools}, "kits": {id: 0/1}}.
    pools: total / in_kits / reserved / checked_out /
           available (ניתן להזמין לבד) / kit_side_available (פנוי במאגר הערכות).
    """
    now = datetime.utcnow()
    start = _naive(start) or now
    end = _naive(end) or start
    relevant = list(RESERVES_FULL_STATUSES | RESERVES_ISSUED_STATUSES)

    # ערכות: חלקים (רק פריטי מלאי), ושריון ליחידות שבערכות פעילות
    kit_rows = db.query(models.KitItem.kit_id, models.KitItem.equipment_id, models.KitItem.quantity_needed, models.Kit.active) \
        .join(models.Kit, models.KitItem.kit_id == models.Kit.id).all()
    parts_all, has_items, kit_reserved = {}, set(), {}
    for kid, eid, need, active in kit_rows:
        has_items.add(kid)
        if eid:
            parts_all.setdefault(kid, []).append((eid, need or 1))
            if active:
                kit_reserved[eid] = kit_reserved.get(eid, 0) + (need or 1)

    want_eq = None
    if eq_ids is not None or kit_ids is not None:
        want_eq = set(eq_ids or [])
        for k in (kit_ids or []):
            want_eq |= {e for e, _ in parts_all.get(k, [])}

    eq_q = db.query(models.Equipment.id, models.Equipment.quantity, models.Equipment.active, models.Equipment.is_key_product)
    if want_eq is not None:
        eq_q = eq_q.filter(models.Equipment.id.in_(list(want_eq) or [-1]))
    eq_rows = eq_q.all()
    eq_info = {i: (q or 0, a) for i, q, a, _k in eq_rows}
    eq_key = {i for i, _q, _a, k in eq_rows if k}

    acc = {}  # eid -> [direct, kit_block, reserved, checked_out]
    booked_kits = set()
    lines = db.query(
        models.OrderItem.id, models.OrderItem.order_id, models.OrderItem.equipment_id, models.OrderItem.kit_id,
        models.OrderItem.from_kit_id, models.OrderItem.quantity, models.OrderItem.quantity_issued,
        models.OrderItem.quantity_returned, models.Order.status, models.Order.loan_date, models.Order.due_date,
        models.Order.requested_at,
    ).join(models.Order, models.OrderItem.order_id == models.Order.id).filter(models.Order.status.in_(relevant)).all()
    for (lid, oid, eid, kid, fkid, q, iss, ret, st, ld, dd, ra) in lines:
        if (exclude_order_item_id and lid == exclude_order_item_id) or (exclude_order_id and oid == exclude_order_id):
            continue
        o_start = ld or ra or now
        o_end = dd or o_start
        if not (start <= o_end and end >= o_start):
            continue
        u = _units(st, q, iss, ret)
        if not u:
            continue
        full = st in RESERVES_FULL_STATUSES
        if eid:
            if fkid:
                booked_kits.add(fkid)
            if want_eq is not None and eid not in want_eq:
                continue
            a = acc.setdefault(eid, [0, 0, 0, 0])
            if fkid:
                a[1] += u
            else:
                a[0] += u
            a[2 if full else 3] += u
        elif kid:  # שורת ערכה ישנה שלא נפרסה
            for peid, need in parts_all.get(kid, []):
                if want_eq is not None and peid not in want_eq:
                    continue
                a = acc.setdefault(peid, [0, 0, 0, 0])
                a[1] += need * u
                a[2 if full else 3] += need * u

    eq_out = {}
    for eid, (total, active) in eq_info.items():
        if not active:
            eq_out[eid] = dict(_EMPTY_POOL)
            continue
        direct, kblock, reserved, checked = acc.get(eid, [0, 0, 0, 0])
        in_kits = min(total, kit_reserved.get(eid, 0))
        standalone = total - in_kits
        overflow = max(0, direct - standalone)
        eq_out[eid] = {
            "total": total, "in_kits": in_kits, "reserved": reserved, "checked_out": checked,
            "available": max(0, standalone - direct),
            "kit_side_available": max(0, in_kits - kblock - overflow),
        }

    kit_q = db.query(models.Kit.id, models.Kit.active)
    if kit_ids is not None:
        kit_q = kit_q.filter(models.Kit.id.in_(list(kit_ids) or [-1]))
    kits_out = {}
    # מגבלת מלאי רק על מוצרי מפתח: ערכה נחסמת רק אם יש בה מוצר מפתח שאינו פנוי.
    # ערכה בלי מוצרי מפתח — אין בדיקת מלאי בכלל.
    for kid, active in kit_q.all():
        if not active or kid not in has_items:
            kits_out[kid] = 0
            continue
        key_parts = [(peid, need) for peid, need in parts_all.get(kid, []) if peid in eq_key]
        if not key_parts:
            kits_out[kid] = 1
            continue
        if kid in booked_kits:
            kits_out[kid] = 0
            continue
        av = 1
        for peid, need in key_parts:
            p = eq_out.get(peid)
            if p is None or not eq_info.get(peid, (0, False))[1]:
                av = 0
                break
            av = min(av, p["kit_side_available"] // need)
        kits_out[kid] = max(0, av)
    return {"eq": eq_out, "kits": kits_out}


def _equipment_pools(
    equipment_id: int,
    db: Session,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    exclude_order_item_id: Optional[int] = None,
    exclude_order_id: Optional[int] = None,
) -> dict:
    """חלוקת המלאי של פריט: מאגר ערכות (רק דרך ערכה) ומאגר בודד (total - בערכות)."""
    snap = _availability_snapshot(db, start, end, exclude_order_item_id, exclude_order_id, eq_ids=[equipment_id])
    return snap["eq"].get(equipment_id, dict(_EMPTY_POOL))


def _equipment_available_in_range(
    equipment_id: int,
    quantity_needed: int,
    db: Session,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    exclude_order_item_id: Optional[int] = None,
    exclude_order_id: Optional[int] = None,
) -> int:
    """כמה יחידות מהפריט זמינות להזמנה *כפריט בודד* (לא דרך ערכה) בטווח."""
    return _equipment_pools(equipment_id, db, start, end, exclude_order_item_id, exclude_order_id)["available"]


def _kit_available_in_range(
    kit_id: int,
    db: Session,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    exclude_order_item_id: Optional[int] = None,
    exclude_order_id: Optional[int] = None,
) -> int:
    """כמה עותקים של הערכה זמינים בטווח (0 או 1 — כל ערכה היא ערכה פיזית אחת)."""
    snap = _availability_snapshot(db, start, end, exclude_order_item_id, exclude_order_id, kit_ids=[kit_id])
    return snap["kits"].get(kit_id, 0)


def _can_edit(order: models.Order, user: models.User) -> bool:
    """האם המשתמש יכול לערוך את ההזמנה?"""
    if order.status in FINAL_STATUSES:
        return False
    if user.role == "admin":
        return True
    # סטודנט: רק ההזמנות שלו, ורק כל עוד לא סופי
    return order.student_id == user.id


def _orders_query(db: Session):
    return db.query(models.Order).options(
        joinedload(models.Order.student),
        joinedload(models.Order.items).joinedload(models.OrderItem.kit).joinedload(models.Kit.items).joinedload(models.KitItem.equipment),
        joinedload(models.Order.items).joinedload(models.OrderItem.equipment),
        joinedload(models.Order.items).joinedload(models.OrderItem.from_kit),
    )


def _notify_late_change(db: Session, order: models.Order, changed_by: models.User, action_desc: str):
    """שולח התראה למנהלי מחסן כשסטודנט/מרצה משנה הזמנה שכבר במצב מתקדם.
    ready / checked_out — הציוד כבר מוקצה/יצא, שינוי מצריך שימת לב.
    לא שולח שינויי מנהל עצמו."""
    if order.status not in ("ready", "checked_out"):
        return
    if changed_by.role == "admin":
        return
    admins = db.query(models.User).filter(
        models.User.role == "admin", models.User.active == True
    ).all()
    for admin in admins:
        try:
            notify(
                db, user_id=admin.id, type_="order_late_change",
                title=f"⚠️ שינוי בהזמנה #{order.id} (סטטוס: {order.status})",
                body=f"{changed_by.name} {action_desc}",
                link=f"/manager/orders/{order.id}",
            )
        except Exception as e:
            print(f"[notify] warning: {e}")


def _kit_base(name: str) -> str:
    """שם ערכה בלי קוד המחסן: 'מצלמה Canon EOS 1200D (DSLR3)' → 'מצלמה Canon EOS 1200D'."""
    n = re.sub(r"\s*\([^()]*\)\s*$", "", name or "")
    n = re.sub(r"\s*#\s*\d+\s*$", "", n).strip()
    return n or (name or "ערכה")


def _summary(order: models.Order):
    kits, loose = {}, {}
    for it in order.items:
        kid = it.from_kit_id or it.kit_id
        if kid:
            k = it.from_kit or it.kit
            if kid not in kits:
                nm = k.name if k else "ערכה"
                kits[kid] = {"type": "kit", "id": kid, "name": nm,
                             "student_name": ((k.display_name_student or "").strip() if k else "") or _kit_base(nm), "qty": 1}
        elif it.equipment_id:
            e = it.equipment
            q = max(it.quantity or 0, it.quantity_issued or 0)
            if it.equipment_id in loose:
                loose[it.equipment_id]["qty"] += q
            else:
                nm = e.name if e else "פריט"
                loose[it.equipment_id] = {"type": "item", "id": it.equipment_id, "name": nm,
                                          "student_name": ((e.display_name_student or "").strip() if e else "") or nm, "qty": q}
    return list(kits.values()) + list(loose.values())


def _enrich(order: models.Order) -> schemas.OrderOut:
    """הוספת שדות מחושבים (item_count, returned_count, is_overdue, days_overdue)."""
    data = schemas.OrderOut.model_validate(order, from_attributes=True)
    data.item_count = len(order.items)
    data.returned_count = sum(1 for it in order.items if it.returned_at is not None)
    data.summary = _summary(order)
    data.kit_count = sum(1 for x in data.summary if x["type"] == "kit")
    data.loose_count = sum(1 for x in data.summary if x["type"] == "item")
    # crew מאוחסן כ-TEXT JSON — פירוק לרשימה
    parsed_crew = _parse_crew(order.crew)
    if parsed_crew is not None:
        try:
            data.crew = [schemas.CrewMember(**c) if isinstance(c, dict) else c for c in parsed_crew]
        except Exception:
            data.crew = None
    if order.status in ("active", "checked_out") and order.due_date:
        now = datetime.utcnow()
        if now > order.due_date:
            delta = now - order.due_date
            data.is_overdue = True
            data.days_overdue = max(1, delta.days + (1 if delta.seconds > 0 else 0))
    return data


def _item_label(item: models.OrderItem) -> str:
    if item.kit:
        return item.kit.name
    if item.equipment:
        return f"{item.equipment.name}" + (f" x{item.quantity}" if (item.quantity or 1) > 1 else "")
    return "פריט"


def _validate_item_payload(db: Session, item: schemas.OrderItemCreate):
    """בודק שהפריט תקין — או kit_id או equipment_id, וקיים במערכת."""
    has_kit = item.kit_id is not None
    has_eq = item.equipment_id is not None
    if has_kit == has_eq:
        raise HTTPException(status_code=400, detail="כל פריט חייב להיות או ערכה או פריט בודד (לא שניהם)")
    if has_kit:
        kit = db.query(models.Kit).filter(models.Kit.id == item.kit_id, models.Kit.active == True).first()
        if not kit:
            raise HTTPException(status_code=404, detail=f"ערכה {item.kit_id} לא נמצאה")
        return kit, None
    eq = db.query(models.Equipment).filter(models.Equipment.id == item.equipment_id, models.Equipment.active == True).first()
    if not eq:
        raise HTTPException(status_code=404, detail=f"פריט {item.equipment_id} לא נמצא")
    return None, eq


# ----------------------------------------------------------------------------
# GET /orders
# ----------------------------------------------------------------------------
def _equipment_breakdown_in_range(
    equipment_id: int,
    db: Session,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
) -> dict:
    """פירוט מלאי לפריט: total / in_kits / reserved / checked_out / available.
    available = מה שניתן להזמין כפריט בודד (לא כולל יחידות ששייכות לערכות)."""
    p = _equipment_pools(equipment_id, db, start, end)
    return {k: p[k] for k in ("total", "in_kits", "reserved", "checked_out", "available")}


@router.get("/availability/check")
def check_availability(
    start: datetime = Query(..., description="מתאריך"),
    end: datetime = Query(..., description="עד תאריך"),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    """בודק זמינות + פירוט מלאי לכל הציוד וכל הערכות בטווח התאריכים.
    מחזיר {equipment: {id: {total, reserved, checked_out, available}}, kits: {id: {available}}}.
    """
    snap = _availability_snapshot(db, start, end)
    active_eq = {i for (i,) in db.query(models.Equipment.id).filter(models.Equipment.active == True).all()}
    active_kits = {i for (i,) in db.query(models.Kit.id).filter(models.Kit.active == True).all()}
    keys = ("total", "in_kits", "reserved", "checked_out", "available")
    equipment_av = {i: {k: p[k] for k in keys} for i, p in snap["eq"].items() if i in active_eq}
    kits_av = {i: {"available": v} for i, v in snap["kits"].items() if i in active_kits}
    return {"equipment": equipment_av, "kits": kits_av, "start": start, "end": end}


@router.get("/inventory/now")
def inventory_now(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    """פירוט מלאי לפי הזמן הנוכחי — לתצוגה בעמוד ניהול ציוד.
    מחזיר {equipment: {id: {total, reserved, checked_out, available}}}."""
    now = datetime.utcnow()
    snap = _availability_snapshot(db, now, now)
    active_eq = {i for (i,) in db.query(models.Equipment.id).filter(models.Equipment.active == True).all()}
    keys = ("total", "in_kits", "reserved", "checked_out", "available")
    equipment_av = {i: {k: p[k] for k in keys} for i, p in snap["eq"].items() if i in active_eq}
    return {"equipment": equipment_av, "now": now}


@router.get("", response_model=List[schemas.OrderOut])
def list_orders(
    status: Optional[str] = Query(None, description="סינון לפי סטטוס (פסיקים מותרים)"),
    student_id: Optional[int] = Query(None),
    open_only: Optional[bool] = Query(None, description="רק הזמנות שעוד פתוחות"),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    q = _orders_query(db)
    if current_user.role == "student":
        q = q.filter(models.Order.student_id == current_user.id)
    elif student_id:
        q = q.filter(models.Order.student_id == student_id)
    if status:
        q = q.filter(models.Order.status.in_(status.split(",")))
    if open_only:
        q = q.filter(models.Order.status.in_(list(EDITABLE_STATUSES)))
    orders = q.order_by(models.Order.requested_at.desc()).all()
    return [_enrich(o) for o in orders]


# ----------------------------------------------------------------------------
# GET /orders/{id}
# ----------------------------------------------------------------------------
@router.get("/{order_id}", response_model=schemas.OrderOut)
def get_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    o = _orders_query(db).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if current_user.role == "student" and o.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="אין הרשאה")
    return _enrich(o)


# ----------------------------------------------------------------------------
# POST /orders — יצירת הזמנה חדשה (סטודנט)
# ----------------------------------------------------------------------------
@router.post("", response_model=schemas.OrderOut)
def create_order(
    payload: schemas.OrderCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    if current_user.role not in ("student", "lecturer"):
        raise HTTPException(status_code=403, detail="רק סטודנט או מרצה יכולים ליצור הזמנה")
    if current_user.status == "blocked":
        raise HTTPException(status_code=403, detail="המשתמש חסום — לא ניתן ליצור הזמנות חדשות")
    if current_user.status == "graduate":
        raise HTTPException(status_code=403, detail="משתמש בסטטוס 'בוגר' — אין הזמנות חדשות")

    # auto-fill: אם לא צויין צוות, מאכלסים את "במאי" בשם המגיש (סטודנט/מרצה)
    initial_crew = payload.crew
    if not initial_crew:
        initial_crew = [schemas.CrewMember(role="במאי", name=current_user.name)]
    elif not any((c.role == "במאי" if hasattr(c, 'role') else c.get('role') == "במאי") for c in initial_crew):
        # אם יש צוות אבל בלי במאי — מוסיפים
        initial_crew = list(initial_crew) + [schemas.CrewMember(role="במאי", name=current_user.name)]

    # מתחילים ב-'draft' — לא נראה למחסן עד שסטודנט שולח (submit)
    order = models.Order(
        student_id=current_user.id,
        status="draft",
        notes=payload.notes,
        preferred_date=payload.preferred_date,
        loan_date=payload.loan_date,
        due_date=payload.due_date,
        production_name=payload.production_name,
        crew=_serialize_crew(initial_crew),
    )
    db.add(order)
    db.flush()

    for it_payload in payload.items:
        kit_obj, _eq = _validate_item_payload(db, it_payload)
        qty = max(1, int(it_payload.quantity or 1))
        if kit_obj:
            # ערכה נפרסת לשורות (כמו בהוספה מתוך ההזמנה), מסומנות from_kit_id
            for ki in (kit_obj.items or []):
                if not ki.equipment_id:
                    continue
                db.add(models.OrderItem(
                    order_id=order.id,
                    equipment_id=ki.equipment_id,
                    from_kit_id=kit_obj.id,
                    quantity=ki.quantity_needed or 1,
                    added_by=current_user.id,
                ))
            continue
        oi = models.OrderItem(
            order_id=order.id,
            kit_id=it_payload.kit_id,
            equipment_id=it_payload.equipment_id,
            quantity=qty,
            added_by=current_user.id,
        )
        db.add(oi)

    log_activity(
        db, user_id=current_user.id,
        action="order.created", entity_type="order", entity_id=order.id,
        description=f"{current_user.name} פתח טיוטת הזמנה",
    )
    # אין הודעה למנהל בשלב draft — הוא יקבל הודעה רק כשסטודנט שולח (submit)

    db.commit()
    db.refresh(order)
    return _enrich(_orders_query(db).filter(models.Order.id == order.id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/submit — סטודנט שולח את הטיוטה למחסן (draft → pending)
# ----------------------------------------------------------------------------
@router.put("/{order_id}/submit", response_model=schemas.OrderOut)
def submit_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if current_user.role == "student" and o.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="אין הרשאה")
    if o.status != "draft":
        raise HTTPException(status_code=400, detail=f"לא ניתן לשלוח — הסטטוס הנוכחי הוא '{o.status}'")
    if not o.items:
        raise HTTPException(status_code=400, detail="לא ניתן לשלוח הזמנה ריקה")

    # בדיקה חוזרת בשליחה — טיוטות לא שומרות מלאי, אז ייתכן שמישהו תפס בינתיים
    if o.loan_date and o.due_date:
        problems = []
        for kit_id in {it.from_kit_id for it in o.items if it.from_kit_id}:
            if _kit_available_in_range(kit_id, db, start=o.loan_date, end=o.due_date, exclude_order_id=o.id) < 1:
                k = db.query(models.Kit).get(kit_id)
                problems.append(f"הערכה '{k.name if k else kit_id}'")
        for it in o.items:
            if it.from_kit_id or not it.equipment or it.returned_at:
                continue
            if it.equipment.is_key_product:
                av = _equipment_available_in_range(it.equipment_id, it.quantity or 1, db,
                                                   start=o.loan_date, end=o.due_date, exclude_order_id=o.id)
                if av < (it.quantity or 1):
                    problems.append(f"'{it.equipment.name}' (זמין {av}, הוזמן {it.quantity})")
        if problems:
            raise HTTPException(status_code=409,
                                detail="לא ניתן לשלוח — נתפס בינתיים: " + ", ".join(problems))

    o.status = "pending"
    o.last_modified_at = datetime.utcnow()

    log_activity(
        db, user_id=current_user.id, action="order.submitted",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} שלח את ההזמנה #{o.id} למחסן ({len(o.items)} פריטים)",
    )
    # התראות למנהלים
    item_names = []
    for it in o.items:
        if it.kit: item_names.append(it.kit.name)
        elif it.equipment:
            q = it.quantity or 1
            item_names.append(f"{it.equipment.name}" + (f" x{q}" if q > 1 else ""))
    summary = " · ".join(item_names[:4]) + (f" + {len(item_names)-4} נוספים" if len(item_names) > 4 else "")
    for admin in db.query(models.User).filter(models.User.role == "admin", models.User.active == True).all():
        notify(
            db, user_id=admin.id, type_="new_order",
            title=f"בקשה חדשה — {len(o.items)} פריטים",
            body=f"{o.student.name if o.student else ''}: {summary}",
            link=f"/manager/orders/{o.id}",
        )

    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/mark_ready — מנהל מסמן שהציוד מוכן (pending → ready)
# ----------------------------------------------------------------------------
@router.put("/{order_id}/mark_ready", response_model=schemas.OrderOut)
def mark_order_ready(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if o.status != "pending":
        raise HTTPException(status_code=400, detail=f"לא ניתן לסמן מוכן — הסטטוס הנוכחי הוא '{o.status}'")

    # אין auto-fill — המנהל יקבע quantity_issued ידנית
    o.status = "ready"
    o.approved_by = current_user.id
    o.last_modified_at = datetime.utcnow()

    log_activity(
        db, user_id=current_user.id, action="order.ready",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} סימן את ההזמנה #{o.id} כמוכנה לאיסוף",
    )

    # 'mark_ready' לא ממלא יותר quantity_issued אוטומטית — המנהל יקבע ידנית
    notify(
        db, user_id=o.student_id, type_="order_ready",
        title="🎒 ההזמנה מוכנה לאיסוף",
        body=f"הזמנה #{o.id} ({len(o.items)} פריטים) ממתינה לך במחסן",
        link=f"/student/orders/{o.id}",
    )
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/check_out — סטודנט חתם וקיבל את הציוד (ready → checked_out)
# ----------------------------------------------------------------------------
@router.put("/{order_id}/check_out", response_model=schemas.OrderOut)
def check_out_order(
    order_id: int,
    payload: Optional[schemas.CheckOutRequest] = None,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if current_user.role == "student" and o.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="אין הרשאה")
    if o.status != "ready":
        raise HTTPException(status_code=400, detail=f"לא ניתן לחתום — הסטטוס הנוכחי הוא '{o.status}'")
    accepted = bool(payload and payload.accept_terms)
    if current_user.role == "student" and not accepted:
        raise HTTPException(status_code=400, detail="יש לסמן שקראת ואתה מסכים לתקנון המחסן")
    if accepted:
        o.terms_accepted_at = datetime.utcnow()

    o.status = "checked_out"
    o.last_modified_at = datetime.utcnow()
    # אין auto-fill — אם המנהל לא קבע quantity_issued, יישאר ריק עד שיקבע

    log_activity(
        db, user_id=current_user.id, action="order.checked_out",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} חתם וקיבל את ההזמנה #{o.id}",
    )
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/mark_returned — מחסן מסמן שהציוד חזר (checked_out → returned)
# ----------------------------------------------------------------------------
@router.put("/{order_id}/mark_returned", response_model=schemas.OrderOut)
def mark_order_returned(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if o.status not in {"checked_out", "ready"}:
        raise HTTPException(status_code=400, detail=f"לא ניתן לסמן חזרה מסטטוס '{o.status}'")

    # ברירת מחדל: quantity_returned = quantity_issued (הכל חזר)
    for it in o.items:
        if not it.quantity_returned:
            it.quantity_returned = it.quantity_issued or it.quantity or 0
        if not it.returned_at:
            it.returned_at = datetime.utcnow()

    o.status = "returned"
    o.last_modified_at = datetime.utcnow()

    log_activity(
        db, user_id=current_user.id, action="order.returned",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} סימן שההזמנה #{o.id} חזרה",
    )
    notify(
        db, user_id=o.student_id, type_="order_returned",
        title="ההזמנה סומנה כחוזרה",
        body=f"הזמנה #{o.id} סומנה כחוזרה למחסן",
        link=f"/student/orders/{o.id}",
    )
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id} — עדכון פרטי הזמנה (הערות/תאריכים)
# ----------------------------------------------------------------------------
@router.put("/{order_id}", response_model=schemas.OrderOut)
def update_order(
    order_id: int,
    payload: schemas.OrderUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if not _can_edit(o, current_user):
        raise HTTPException(status_code=403, detail="לא ניתן לעריכה — הזמנה סגורה או שאין הרשאה")

    if payload.notes is not None:
        o.notes = payload.notes
    if payload.preferred_date is not None:
        o.preferred_date = payload.preferred_date
    if payload.loan_date is not None:
        o.loan_date = payload.loan_date
    if payload.due_date is not None:
        o.due_date = payload.due_date
    if payload.production_name is not None:
        o.production_name = payload.production_name
    if payload.crew is not None:
        o.crew = _serialize_crew(payload.crew)

    if current_user.role == "admin":
        if payload.manager_notes is not None:
            o.manager_notes = payload.manager_notes

    o.last_modified_at = datetime.utcnow()
    log_activity(
        db, user_id=current_user.id, action="order.updated",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} עדכן את ההזמנה #{o.id}",
    )
    db.commit()
    db.refresh(o)
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# POST /orders/{id}/items — הוספת פריט
# ----------------------------------------------------------------------------
@router.post("/{order_id}/items", response_model=schemas.OrderOut)
def add_item(
    order_id: int,
    item: schemas.OrderItemCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if not _can_edit(o, current_user):
        raise HTTPException(status_code=403, detail="לא ניתן להוסיף — ההזמנה סגורה")

    kit, eq = _validate_item_payload(db, item)
    # מנהל שמוסיף ישר ל"יצא": הוזמן=0, יצא=N
    as_issued = bool(item.as_issued) and current_user.role == "admin"
    issued_n = max(1, int(item.quantity_issued or item.quantity or 1)) if as_issued else None
    qty = 0 if as_issued else max(1, int(item.quantity or 1))

    # --- אכיפת מלאי לפריט בודד: רק מוצרי מפתח מוגבלים ---
    # (מוצר מפתח ששייך לערכה — היחידות של הערכה לא יוצאות לבד, רק העודף)
    if eq and o.loan_date and o.due_date:
        in_kits = _kit_reserved_units(eq.id, db)
        if eq.is_key_product:
            existing = next((it for it in o.items if it.equipment_id == eq.id
                             and not it.from_kit_id and it.returned_at is None), None)
            available = _equipment_available_in_range(
                eq.id, qty, db, start=o.loan_date, end=o.due_date,
                exclude_order_id=o.id,
            )
            # שורות ישירות אחרות של אותו פריט בהזמנה הזו
            other_direct = sum((x.quantity or 0) for x in o.items if x.equipment_id == eq.id
                               and not x.from_kit_id and x.returned_at is None
                               and (not existing or x.id != existing.id))
            available = max(0, available - other_direct)
            wanted_total = (existing.quantity if existing else 0) + (issued_n if as_issued else qty)
            if available < wanted_total:
                dates = f"{o.loan_date.strftime('%d/%m')} - {o.due_date.strftime('%d/%m')}"
                if in_kits > 0:
                    msg = (f"'{eq.name}' שייך לערכה — ניתן להשאיל אותו לבד רק {available} "
                           f"יחידות בתאריכים {dates}. להשאלת היתר יש להזמין את הערכה.")
                else:
                    msg = (f"'{eq.name}' — מוצר מפתח. זמין רק {available} בתאריכים {dates}. "
                           f"לא ניתן להזמין {wanted_total}.")
                raise HTTPException(status_code=409, detail=msg)

    # --- אכיפת זמינות ערכה (כל ערכה היא ערכה פיזית אחת) ---
    if kit and o.loan_date and o.due_date:
        kit_av = _kit_available_in_range(kit.id, db, start=o.loan_date, end=o.due_date, exclude_order_id=o.id)
        already = any(it.from_kit_id == kit.id for it in o.items)
        if already or kit_av < 1:
            raise HTTPException(
                status_code=409,
                detail=f"הערכה '{kit.name}' לא זמינה בתאריכים {o.loan_date.strftime('%d/%m')} - {o.due_date.strftime('%d/%m')}"
                       + (" (כבר נמצאת בהזמנה)" if already else "."),
            )

    # --- ערכה: הרחבה לפריטים בודדים (במקום שורת "ערכה" אחת) ---
    # לפי בקשת לקוח — הזמנת ערכה פורשת אוטומטית את כל הפריטים בה כשורות נפרדות
    if kit:
        added_items = []
        for kit_item in (kit.items or []):
            if not kit_item.equipment_id:
                continue
            needed = (kit_item.quantity_needed or 1)
            # אם הציוד הזה כבר קיים בהזמנה — נגדיל כמות
            existing = next(
                (it for it in o.items
                 if it.equipment_id == kit_item.equipment_id and it.from_kit_id == kit.id
                 and it.returned_at is None),
                None
            )
            if existing:
                existing.quantity = (existing.quantity or 0) + (0 if as_issued else needed)
                if as_issued:
                    existing.quantity_issued = (existing.quantity_issued or 0) + needed
            else:
                db.add(models.OrderItem(
                    order_id=o.id,
                    equipment_id=kit_item.equipment_id,
                    from_kit_id=kit.id,
                    quantity=0 if as_issued else needed,
                    quantity_issued=needed if as_issued else None,
                    added_by=current_user.id,
                ))
                added_items.append(kit_item.equipment.name if kit_item.equipment else "פריט")

        o.last_modified_at = datetime.utcnow()
        log_activity(
            db, user_id=current_user.id, action="order.kit_expanded",
            entity_type="order", entity_id=o.id,
            description=f"{current_user.name} הוסיף ערכה '{kit.name}' (הורחבה ל-{len(kit.items or [])} פריטים)",
        )
        # התראה למחסן אם ההזמנה מעבר לpending (שינוי מאוחר)
        _notify_late_change(db, o, current_user, f"הוסיף פריטי ערכה '{kit.name}'")
        db.commit()
        return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())

    # --- ציוד בודד ---
    # אם כבר קיים פריט זהה ב-active (לא הוחזר) — מגדיל כמות
    if item.equipment_id is not None:
        existing = next(
            (it for it in o.items
             if it.equipment_id == item.equipment_id and not it.from_kit_id
             and it.returned_at is None),
            None
        )
        if existing:
            if as_issued:
                existing.quantity_issued = (existing.quantity_issued or 0) + issued_n
            else:
                existing.quantity += qty
            o.last_modified_at = datetime.utcnow()
            log_activity(
                db, user_id=current_user.id, action="order.item_quantity_increased",
                entity_type="order", entity_id=o.id,
                description=f"{current_user.name} הגדיל כמות של '{eq.name}' (+{qty})",
            )
            _notify_late_change(db, o, current_user, f"עדכן כמות של '{eq.name}'")
            db.commit()
            return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())

    oi = models.OrderItem(
        order_id=o.id,
        equipment_id=item.equipment_id,
        quantity=qty,
        quantity_issued=issued_n if as_issued else None,
        added_by=current_user.id,
    )
    db.add(oi)
    o.last_modified_at = datetime.utcnow()
    log_activity(
        db, user_id=current_user.id, action="order.item_added",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} הוסיף '{eq.name}' x{qty} להזמנה #{o.id}",
    )
    _notify_late_change(db, o, current_user, f"הוסיף '{eq.name}'")
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/items/{item_id} — עדכון פריט (כמות / סימון החזרה)
# ----------------------------------------------------------------------------
@router.put("/{order_id}/items/{item_id}", response_model=schemas.OrderOut)
def update_item(
    order_id: int,
    item_id: int,
    payload: schemas.OrderItemUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    it = next((x for x in o.items if x.id == item_id), None)
    if not it:
        raise HTTPException(status_code=404, detail="פריט לא נמצא בהזמנה")

    # סימון "הוחזר" — רק מנהל יכול
    if payload.mark_returned is True:
        if current_user.role != "admin":
            raise HTTPException(status_code=403, detail="רק מנהל יכול לסמן החזרה")
        it.returned_at = datetime.utcnow()
        it.quantity_returned = it.quantity_issued or it.quantity or 1
        o.last_modified_at = datetime.utcnow()
        log_activity(
            db, user_id=current_user.id, action="order.item_returned",
            entity_type="order", entity_id=o.id,
            description=f"{current_user.name} סימן '{_item_label(it)}' כהוחזר",
        )
        db.commit()
        return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())

    if not _can_edit(o, current_user):
        raise HTTPException(status_code=403, detail="לא ניתן לעריכה — ההזמנה סגורה")

    if payload.quantity is not None:
        old_qty = it.quantity
        # מנהל יכול להשאיר שורה עם הוזמן=0 (פריט שנוסף ישר ל"יצא")
        new_qty = max(0 if current_user.role == "admin" else 1, int(payload.quantity))
        # שורה שנפרסה מערכה — הכמות נקבעת לפי הערכה (אפשר להוריד, לא להעלות)
        if it.from_kit_id and new_qty > old_qty and current_user.role != "admin":
            raise HTTPException(status_code=409,
                                detail=f"'{_item_label(it)}' הגיע מערכה — לא ניתן להגדיל כמות. הזמן את הפריט בנפרד.")
        # פריט בודד: מוצר מפתח או פריט ששייך לערכה — לא לחרוג מהזמין לבד
        if (not it.from_kit_id and it.equipment and new_qty > old_qty and o.loan_date and o.due_date
                and it.equipment.is_key_product):
            available = _equipment_available_in_range(
                it.equipment_id, new_qty, db,
                start=o.loan_date, end=o.due_date,
                exclude_order_item_id=it.id,  # לא לספור את הפריט הזה עצמו כחוסם
            )
            if available < new_qty:
                raise HTTPException(
                    status_code=409,
                    detail=f"'{it.equipment.name}' — זמין לבד רק {available} בתאריכים אלה. לא ניתן להעלות ל-{new_qty}."
                )
        it.quantity = new_qty
        if old_qty != it.quantity:
            _notify_late_change(db, o, current_user,
                                f"שינה כמות של '{_item_label(it)}' מ-{old_qty} ל-{it.quantity}")

    # quantity_issued / quantity_returned — מנהל בלבד
    if current_user.role == "admin":
        if payload.quantity_issued is not None:
            it.quantity_issued = max(0, int(payload.quantity_issued))
        if payload.quantity_returned is not None:
            new_returned = max(0, int(payload.quantity_returned))
            # מגביל ש-quantity_returned <= quantity_issued
            it.quantity_returned = min(new_returned, it.quantity_issued or 0)
            if it.quantity_returned > 0 and not it.returned_at:
                it.returned_at = datetime.utcnow()
        if payload.returned_at is not None:
            it.returned_at = payload.returned_at

    o.last_modified_at = datetime.utcnow()
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# DELETE /orders/{id}/items/{item_id} — הסרת פריט
# ----------------------------------------------------------------------------
@router.delete("/{order_id}/items/{item_id}", response_model=schemas.OrderOut)
def remove_item(
    order_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if not _can_edit(o, current_user):
        raise HTTPException(status_code=403, detail="לא ניתן להסיר — ההזמנה סגורה")

    it = next((x for x in o.items if x.id == item_id), None)
    if not it:
        raise HTTPException(status_code=404, detail="פריט לא נמצא")

    label = _item_label(it)
    db.delete(it)
    o.last_modified_at = datetime.utcnow()
    log_activity(
        db, user_id=current_user.id, action="order.item_removed",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} הסיר '{label}' מההזמנה #{o.id}",
    )
    _notify_late_change(db, o, current_user, f"הסיר '{label}' מההזמנה")
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# DELETE /orders/{id}/kits/{kit_id} — הסרת ערכה שלמה (כל השורות שנפרסו ממנה)
# ----------------------------------------------------------------------------
@router.delete("/{order_id}/kits/{kit_id}", response_model=schemas.OrderOut)
def remove_kit(
    order_id: int,
    kit_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if not _can_edit(o, current_user):
        raise HTTPException(status_code=403, detail="לא ניתן להסיר — ההזמנה סגורה")
    lines = [x for x in o.items if x.from_kit_id == kit_id or x.kit_id == kit_id]
    if not lines:
        raise HTTPException(status_code=404, detail="הערכה לא נמצאה בהזמנה")
    kit = db.query(models.Kit).get(kit_id)
    label = kit.name if kit else "ערכה"
    for x in lines:
        db.delete(x)
    o.last_modified_at = datetime.utcnow()
    log_activity(
        db, user_id=current_user.id, action="order.kit_removed",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} הסיר את הערכה '{label}' ({len(lines)} פריטים) מההזמנה #{o.id}",
    )
    _notify_late_change(db, o, current_user, f"הסיר את הערכה '{label}'")
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/kits/{kit_id}/swap — מחסן מחליף איזו ערכה בפועל יוצאת
# ----------------------------------------------------------------------------
@router.put("/{order_id}/kits/{kit_id}/swap", response_model=schemas.OrderOut)
def swap_kit(
    order_id: int,
    kit_id: int,
    payload: schemas.SwapRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if o.status in FINAL_STATUSES:
        raise HTTPException(status_code=403, detail="ההזמנה סגורה")
    new_kit = db.query(models.Kit).filter(models.Kit.id == payload.new_kit_id, models.Kit.active == True).first()
    if not new_kit:
        raise HTTPException(status_code=404, detail="הערכה החדשה לא נמצאה")
    if new_kit.id == kit_id:
        return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())
    if any(x.from_kit_id == new_kit.id for x in o.items):
        raise HTTPException(status_code=409, detail=f"הערכה '{new_kit.name}' כבר בהזמנה")
    old_lines = [x for x in o.items if x.from_kit_id == kit_id or x.kit_id == kit_id]
    if not old_lines:
        raise HTTPException(status_code=404, detail="הערכה לא נמצאה בהזמנה")
    if o.loan_date and o.due_date:
        av = _kit_available_in_range(new_kit.id, db, start=o.loan_date, end=o.due_date, exclude_order_id=o.id)
        if av < 1:
            raise HTTPException(status_code=409, detail=f"הערכה '{new_kit.name}' לא זמינה בתאריכים")
    # האם השורות הישנות סומנו כ"יצא"? אם כן — גם החדשות מסומנות יצא לפי הנדרש
    was_issued = any((x.quantity_issued or 0) > 0 for x in old_lines)
    was_requested_zero = all((x.quantity or 0) == 0 for x in old_lines)
    old_kit = db.query(models.Kit).get(kit_id)
    for x in old_lines:
        db.delete(x)
    db.flush()
    for ki in (new_kit.items or []):
        if not ki.equipment_id:
            continue
        need = ki.quantity_needed or 1
        db.add(models.OrderItem(
            order_id=o.id, equipment_id=ki.equipment_id, from_kit_id=new_kit.id,
            quantity=0 if was_requested_zero else need,
            quantity_issued=need if was_issued else None,
            added_by=current_user.id,
        ))
    o.last_modified_at = datetime.utcnow()
    log_activity(
        db, user_id=current_user.id, action="order.kit_swapped",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} החליף ערכה '{old_kit.name if old_kit else kit_id}' ← '{new_kit.name}' בהזמנה #{o.id}",
    )
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/items/{item_id}/swap — מחסן מחליף פריט בפריט אחר (למשל מוניטור A ← B)
# ----------------------------------------------------------------------------
@router.put("/{order_id}/items/{item_id}/swap", response_model=schemas.OrderOut)
def swap_item(
    order_id: int,
    item_id: int,
    payload: schemas.SwapRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if o.status in FINAL_STATUSES:
        raise HTTPException(status_code=403, detail="ההזמנה סגורה")
    it = next((x for x in o.items if x.id == item_id), None)
    if not it or not it.equipment_id:
        raise HTTPException(status_code=404, detail="פריט לא נמצא")
    new_eq = db.query(models.Equipment).filter(models.Equipment.id == payload.new_equipment_id, models.Equipment.active == True).first()
    if not new_eq:
        raise HTTPException(status_code=404, detail="הפריט החדש לא נמצא")
    if new_eq.id == it.equipment_id:
        return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())
    need = max(it.quantity or 0, it.quantity_issued or 0) or 1
    limited = bool(new_eq.is_key_product)
    if limited and o.loan_date and o.due_date and not it.from_kit_id:
        av = _equipment_available_in_range(new_eq.id, need, db, start=o.loan_date, end=o.due_date, exclude_order_id=o.id)
        av -= sum((x.quantity or 0) for x in o.items if x.equipment_id == new_eq.id and not x.from_kit_id)
        if av < need:
            raise HTTPException(status_code=409, detail=f"'{new_eq.name}' — זמין רק {max(0, av)} בתאריכים")
    old_name = it.equipment.name if it.equipment else ""
    it.equipment_id = new_eq.id
    o.last_modified_at = datetime.utcnow()
    log_activity(
        db, user_id=current_user.id, action="order.item_swapped",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} החליף '{old_name}' ← '{new_eq.name}' בהזמנה #{o.id}",
    )
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/reopen — החייאת הזמנה שנסגרה / בוטלה / נדחתה
# ----------------------------------------------------------------------------
@router.put("/{order_id}/reopen", response_model=schemas.OrderOut)
def reopen_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if o.status not in FINAL_STATUSES:
        raise HTTPException(status_code=400, detail="ההזמנה לא סגורה")
    if current_user.role != "admin":
        # סטודנט יכול להחזיר רק הזמנה שלו שהוא עצמו ביטל — חוזרת לטיוטה
        if o.student_id != current_user.id or o.status != "cancelled":
            raise HTTPException(status_code=403, detail="רק המחסן יכול לפתוח מחדש הזמנה זו")
        new_status = "draft"
    elif o.status == "closed":
        # אם כבר יצא ציוד — חוזרת ל"יצא", אחרת לממתינה
        new_status = "checked_out" if any((it.quantity_issued or 0) > 0 for it in o.items) else "pending"
    else:
        new_status = "pending"
    old = o.status
    o.status = new_status
    o.closed_at = None
    o.closed_by = None
    o.close_result = None
    o.last_modified_at = datetime.utcnow()
    log_activity(
        db, user_id=current_user.id, action="order.reopened",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} פתח מחדש את ההזמנה #{o.id} ({old} → {new_status})",
    )
    if current_user.role == "admin" and o.student_id:
        notify(db, user_id=o.student_id, type_="order_reopened", title="ההזמנה נפתחה מחדש",
               body=f"הזמנה #{o.id} נפתחה מחדש על ידי המחסן", link=f"/student/orders/{o.id}")
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/approve — אישור מנהל
# ----------------------------------------------------------------------------
@router.put("/{order_id}/approve", response_model=schemas.OrderOut)
def approve_order(
    order_id: int,
    payload: schemas.OrderApprove,
    force: bool = Query(False, description="לאשר גם אם אין מספיק מלאי"),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if o.status not in {"pending"}:
        raise HTTPException(status_code=400, detail="ניתן לאשר רק הזמנה ממתינה")
    if not o.items:
        raise HTTPException(status_code=400, detail="לא ניתן לאשר הזמנה ריקה")

    # בדיקת זמינות פר-פריט בטווח התאריכים המבוקש (מונע over-allocation)
    if not force:
        shortage = []
        # ערכות שנפרסו לשורות — בודקים פעם אחת לכל ערכה (ולא כל חלק מול המאגר הבודד)
        for kit_id in {it.from_kit_id for it in o.items if it.from_kit_id and not it.returned_at}:
            if _kit_available_in_range(kit_id, db, start=payload.loan_date, end=payload.due_date,
                                       exclude_order_id=o.id) < 1:
                k = db.query(models.Kit).get(kit_id)
                shortage.append(f"{k.name if k else 'ערכה'}: הערכה תפוסה בתאריכים")
        for it in o.items:
            if it.returned_at or it.from_kit_id:
                continue
            if it.equipment_id:
                if not (it.equipment and it.equipment.is_key_product):
                    continue  # רק מוצרי מפתח מוגבלים במלאי
                avail = _equipment_available_in_range(
                    it.equipment_id, it.quantity or 1, db,
                    start=payload.loan_date, end=payload.due_date,
                    exclude_order_id=o.id,  # ההזמנה הזו לא חוסמת את עצמה
                )
                if avail < (it.quantity or 1):
                    shortage.append(f"{it.equipment.name}: דרוש {it.quantity}, זמין {avail}")
            elif it.kit_id:
                avail = _kit_available_in_range(
                    it.kit_id, db,
                    start=payload.loan_date, end=payload.due_date,
                    exclude_order_id=o.id,
                )
                if avail < (it.quantity or 1):
                    shortage.append(f"{it.kit.name}: דרוש {it.quantity}, זמין {avail}")
        if shortage:
            raise HTTPException(status_code=409, detail={
                "code": "insufficient_stock",
                "message": "אין מספיק מלאי בטווח התאריכים",
                "items": shortage,
                "hint": "ניתן לאשר בכל זאת עם force=true"
            })

    # /approve הופך לכיסוי תאימות אחורה — מסמן 'ready' (מוכן לאיסוף)
    o.status = "ready"
    o.loan_date = payload.loan_date
    o.due_date = payload.due_date
    o.manager_notes = payload.manager_notes
    o.approved_by = current_user.id
    o.last_modified_at = datetime.utcnow()
    # אין auto-fill ל-quantity_issued — המנהל קובע ידנית

    log_activity(
        db, user_id=current_user.id, action="order.approved",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} אישר וסימן את ההזמנה #{o.id} כמוכנה",
    )
    notify(
        db, user_id=o.student_id, type_="order_approved",
        title="ההזמנה אושרה ומוכנה לאיסוף ✓",
        body=f"הזמנה #{o.id} ({len(o.items)} פריטים) אושרה ומוכנה לאיסוף",
        link=f"/student/orders/{o.id}",
    )
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/reject
# ----------------------------------------------------------------------------
@router.put("/{order_id}/reject", response_model=schemas.OrderOut)
def reject_order(
    order_id: int,
    payload: schemas.OrderReject,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if o.status not in {"pending"}:
        raise HTTPException(status_code=400, detail="ניתן לדחות רק הזמנה ממתינה")

    o.status = "rejected"
    o.manager_notes = payload.manager_notes
    o.approved_by = current_user.id
    o.last_modified_at = datetime.utcnow()

    reason = payload.manager_notes or ""
    log_activity(
        db, user_id=current_user.id, action="order.rejected",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} דחה את ההזמנה #{o.id}" + (f" — {reason}" if reason else ""),
    )
    notify(
        db, user_id=o.student_id, type_="order_rejected",
        title="ההזמנה נדחתה",
        body=f"הזמנה #{o.id}" + (f": {reason}" if reason else ""),
        link=f"/student/orders/{o.id}",
    )
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/close — סגירה סופית ע"י מנהל
# ----------------------------------------------------------------------------
@router.put("/{order_id}/close", response_model=schemas.OrderOut)
def close_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if o.status in FINAL_STATUSES:
        raise HTTPException(status_code=400, detail="ההזמנה כבר נסגרה")

    # סגור תקין / סגור עם פער: כל מה שיצא חזר?
    gap = False
    for it in o.items:
        out = it.quantity_issued if it.quantity_issued is not None else (it.quantity or 0)
        if (it.quantity_returned or 0) < out:
            gap = True
            break
    o.close_result = "gap" if gap else "ok"
    o.status = "closed"
    o.closed_at = datetime.utcnow()
    o.closed_by = current_user.id
    o.last_modified_at = datetime.utcnow()
    log_activity(
        db, user_id=current_user.id, action="order.closed",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} סגר את ההזמנה #{o.id} — " + ("עם פער" if gap else "תקין"),
    )
    notify(
        db, user_id=o.student_id, type_="order_closed",
        title="ההזמנה נסגרה",
        body=f"הזמנה #{o.id} סומנה כסגורה",
        link=f"/student/orders/{o.id}",
    )
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())


# ----------------------------------------------------------------------------
# PUT /orders/{id}/cancel — ביטול ע"י סטודנט (לפני אישור)
# ----------------------------------------------------------------------------
@router.put("/{order_id}/cancel", response_model=schemas.OrderOut)
def cancel_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    o = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="הזמנה לא נמצאה")
    if current_user.role == "student" and o.student_id != current_user.id:
        raise HTTPException(status_code=403, detail="אין הרשאה")
    if o.status != "pending":
        raise HTTPException(status_code=400, detail="ניתן לבטל רק הזמנה ממתינה")

    o.status = "cancelled"
    o.last_modified_at = datetime.utcnow()
    log_activity(
        db, user_id=current_user.id, action="order.cancelled",
        entity_type="order", entity_id=o.id,
        description=f"{current_user.name} ביטל את ההזמנה #{o.id}",
    )
    db.commit()
    return _enrich(_orders_query(db).filter(models.Order.id == order_id).first())
