import json
from pydantic import BaseModel, EmailStr, ConfigDict, field_validator
from typing import Optional, List, Any
from datetime import datetime


# Auth schemas
class LoginRequest(BaseModel):
    email: str
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str
    user: dict


# User schemas
class UserBase(BaseModel):
    name: str
    email: str
    role: str = "student"  # 'admin' / 'student' / 'lecturer'
    year: Optional[int] = None
    student_id: Optional[str] = None
    phone: Optional[str] = None
    status: str = "active"  # 'active' / 'graduate' / 'blocked'


class UserCreate(UserBase):
    password: str


class UserUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    year: Optional[int] = None
    student_id: Optional[str] = None
    phone: Optional[str] = None
    active: Optional[bool] = None
    status: Optional[str] = None
    password: Optional[str] = None


class UserOut(UserBase):
    id: int
    active: bool
    created_at: datetime

    class Config:
        from_attributes = True


class UserBulkUpdate(BaseModel):
    """עדכון גורף — מעדכן רשימה של משתמשים לפי IDs.
    כל שדה אופציונלי; רק שדות שמוגדרים יישלחו."""
    user_ids: List[int]
    year: Optional[int] = None
    status: Optional[str] = None
    role: Optional[str] = None
    active: Optional[bool] = None


class EquipmentBulkUpdate(BaseModel):
    """עדכון גורף לפריטי ציוד — משמש לספירת מלאי / שינויים המוניים."""
    model_config = ConfigDict(protected_namespaces=())

    equipment_ids: List[int]
    category: Optional[str] = None
    tags: Optional[str] = None
    location: Optional[str] = None
    allowed_years: Optional[str] = None
    is_key_product: Optional[bool] = None
    insured: Optional[bool] = None
    active: Optional[bool] = None


# Equipment schemas
class EquipmentBase(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    name: str
    display_name_student: Optional[str] = None  # שם לסטודנט; ריק = same as name
    category: str
    tags: Optional[str] = None  # קטגוריות נוספות "סאונד,מצלמה"
    quantity: int = 1
    insured: bool = False
    price: float = 0.0
    location: Optional[str] = None
    manufacturer: Optional[str] = None
    model_name: Optional[str] = None
    tag_id: Optional[str] = None
    image_url: Optional[str] = None
    notes: Optional[str] = None
    min_year: int = 1
    max_year: int = 4
    allowed_years: Optional[str] = None
    is_key_product: bool = False


class EquipmentCreate(EquipmentBase):
    pass


class EquipmentUpdate(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    name: Optional[str] = None
    display_name_student: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[str] = None
    quantity: Optional[int] = None
    insured: Optional[bool] = None
    price: Optional[float] = None
    location: Optional[str] = None
    manufacturer: Optional[str] = None
    model_name: Optional[str] = None
    tag_id: Optional[str] = None
    image_url: Optional[str] = None
    notes: Optional[str] = None
    min_year: Optional[int] = None
    max_year: Optional[int] = None
    allowed_years: Optional[str] = None
    is_key_product: Optional[bool] = None
    active: Optional[bool] = None


class EquipmentOut(EquipmentBase):
    id: int
    active: bool
    created_at: datetime

    class Config:
        from_attributes = True


# Kit schemas
class KitItemCreate(BaseModel):
    equipment_id: Optional[int] = None  # אם None → פריט חופשי
    custom_name: Optional[str] = None    # רק לפריט חופשי
    quantity_needed: int = 1


class KitItemOut(BaseModel):
    id: int
    equipment_id: Optional[int] = None
    custom_name: Optional[str] = None
    quantity_needed: int
    equipment: Optional[EquipmentOut] = None

    class Config:
        from_attributes = True


class KitBase(BaseModel):
    name: str
    display_name_student: Optional[str] = None  # שם שהסטודנט רואה — ערכות עם אותו שם מקובצות לשורה אחת
    allowed_years: Optional[str] = None          # "1,3,7" — מי רשאי להזמין; ריק = לפי min/max
    name_en: Optional[str] = None
    description: Optional[str] = None
    category: str
    min_year: int = 1
    max_year: int = 4
    image_url: Optional[str] = None


class KitCreate(KitBase):
    items: List[KitItemCreate] = []


class KitUpdate(BaseModel):
    name: Optional[str] = None
    display_name_student: Optional[str] = None
    allowed_years: Optional[str] = None
    name_en: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    min_year: Optional[int] = None
    max_year: Optional[int] = None
    image_url: Optional[str] = None
    active: Optional[bool] = None
    items: Optional[List[KitItemCreate]] = None


class KitOut(KitBase):
    id: int
    active: bool
    created_at: datetime
    items: List[KitItemOut] = []

    class Config:
        from_attributes = True


class KitAvailability(BaseModel):
    is_available: bool
    count_available: int


# Loan schemas
class LoanRequestCreate(BaseModel):
    """תאימות אחורה: יצירת בקשה לערכה בודדת."""
    kit_id: Optional[int] = None
    equipment_id: Optional[int] = None  # חדש: ניתן לבקש פריט בודד
    quantity: int = 1
    notes: Optional[str] = None
    preferred_date: Optional[datetime] = None


class LoanBatchItem(BaseModel):
    """פריט בעגלה — או ערכה או ציוד."""
    kit_id: Optional[int] = None
    equipment_id: Optional[int] = None
    quantity: int = 1


class LoanBatchCreate(BaseModel):
    """שליחה של עגלת קניות שלמה — כמה ערכות ופריטים יחד."""
    items: List[LoanBatchItem]
    notes: Optional[str] = None
    preferred_date: Optional[datetime] = None


class LoanApprove(BaseModel):
    loan_date: datetime
    due_date: datetime
    manager_notes: Optional[str] = None


class LoanReject(BaseModel):
    manager_notes: Optional[str] = None


class LoanOut(BaseModel):
    id: int
    student_id: int
    kit_id: Optional[int] = None
    equipment_id: Optional[int] = None
    quantity: int = 1
    batch_id: Optional[str] = None
    status: str
    requested_at: datetime
    loan_date: Optional[datetime] = None
    due_date: Optional[datetime] = None
    return_date: Optional[datetime] = None
    notes: Optional[str] = None
    manager_notes: Optional[str] = None
    approved_by: Optional[int] = None
    preferred_date: Optional[datetime] = None
    student: Optional[UserOut] = None
    kit: Optional[KitOut] = None
    equipment: Optional[EquipmentOut] = None
    is_overdue: bool = False
    days_overdue: int = 0

    class Config:
        from_attributes = True


class DashboardStats(BaseModel):
    total_equipment: int
    active_kits: int
    open_loans: int
    pending_requests: int


# Order schemas (architecture חדש — מחליף את LoanRequest)
class OrderItemCreate(BaseModel):
    kit_id: Optional[int] = None
    equipment_id: Optional[int] = None
    quantity: int = 1
    # מנהל בלבד: הוספה ישירות לעמודת "יצא" (הוזמן=0, יצא=quantity_issued; בערכה — יצא=כמות נדרשת)
    as_issued: Optional[bool] = None
    quantity_issued: Optional[int] = None


class SwapRequest(BaseModel):
    new_kit_id: Optional[int] = None
    new_equipment_id: Optional[int] = None


class OrderItemUpdate(BaseModel):
    quantity: Optional[int] = None
    quantity_issued: Optional[int] = None     # מנהל בלבד
    quantity_returned: Optional[int] = None   # מנהל בלבד
    returned_at: Optional[datetime] = None
    mark_returned: Optional[bool] = None  # קיצור — סימון 'הוחזר במלואו'


class OrderItemOut(BaseModel):
    id: int
    order_id: int
    kit_id: Optional[int] = None
    equipment_id: Optional[int] = None
    from_kit_id: Optional[int] = None
    quantity: int = 1
    quantity_issued: Optional[int] = None     # null = טרם נקבע; 0 = פער מסומן
    quantity_returned: Optional[int] = None
    returned_at: Optional[datetime] = None
    added_at: datetime
    added_by: Optional[int] = None
    kit: Optional[KitOut] = None
    equipment: Optional[EquipmentOut] = None

    class Config:
        from_attributes = True


class CrewMember(BaseModel):
    name: str
    role: Optional[str] = None


class OrderCreate(BaseModel):
    """יצירת הזמנה ראשונית — אפשר עם או בלי פריטים."""
    items: List[OrderItemCreate] = []
    notes: Optional[str] = None
    preferred_date: Optional[datetime] = None
    loan_date: Optional[datetime] = None       # מ-
    due_date: Optional[datetime] = None         # עד-
    production_name: Optional[str] = None
    crew: Optional[List[CrewMember]] = None


class OrderUpdate(BaseModel):
    """עדכון פרטי הזמנה — סטודנט יכול לעדכן notes/dates/production/crew; מנהל גם manager_notes."""
    notes: Optional[str] = None
    manager_notes: Optional[str] = None
    preferred_date: Optional[datetime] = None
    loan_date: Optional[datetime] = None
    due_date: Optional[datetime] = None
    production_name: Optional[str] = None
    crew: Optional[List[CrewMember]] = None


class OrderApprove(BaseModel):
    loan_date: datetime
    due_date: datetime
    manager_notes: Optional[str] = None


class OrderReject(BaseModel):
    manager_notes: Optional[str] = None


class OrderOut(BaseModel):
    id: int
    student_id: int
    status: str
    requested_at: datetime
    preferred_date: Optional[datetime] = None
    loan_date: Optional[datetime] = None
    due_date: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    close_result: Optional[str] = None
    terms_accepted_at: Optional[datetime] = None
    production_name: Optional[str] = None
    crew: Optional[List[CrewMember]] = None  # parsed JSON
    notes: Optional[str] = None
    manager_notes: Optional[str] = None
    approved_by: Optional[int] = None
    closed_by: Optional[int] = None
    last_modified_at: datetime
    student: Optional[UserOut] = None
    items: List[OrderItemOut] = []
    # שדות מחושבים
    item_count: int = 0
    returned_count: int = 0
    # תקציר להצגה ברשימות: ערכה = שורה אחת (לא כל החלקים שלה)
    # [{"type": "kit"|"item", "name": str, "student_name": str, "qty": int}]
    summary: List[dict] = []
    kit_count: int = 0
    loose_count: int = 0
    is_overdue: bool = False
    days_overdue: int = 0

    class Config:
        from_attributes = True

    @field_validator('crew', mode='before')
    @classmethod
    def _parse_crew(cls, v: Any):
        """ה-DB שומר את crew כ-TEXT JSON. אם זה string — נפרק לרשימה."""
        if v is None or isinstance(v, list):
            return v
        if isinstance(v, str):
            s = v.strip()
            if not s:
                return None
            try:
                parsed = json.loads(s)
                return parsed if isinstance(parsed, list) else None
            except Exception:
                return None
        return v


class CheckOutRequest(BaseModel):
    accept_terms: Optional[bool] = None


class StudyYearIn(BaseModel):
    name: Optional[str] = None
    sort_order: Optional[int] = None
    active: Optional[bool] = None


class StudyYearOut(BaseModel):
    id: int
    name: str
    sort_order: int = 0
    active: bool = True

    class Config:
        from_attributes = True


class SettingsIn(BaseModel):
    terms_url: Optional[str] = None
