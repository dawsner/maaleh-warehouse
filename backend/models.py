from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.orm import relationship
from datetime import datetime
from database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(String, default="student")  # 'admin' / 'student' / 'lecturer'
    year = Column(Integer, nullable=True)  # 1-5 for students; null for staff
    student_id = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    active = Column(Boolean, default=True)
    # סטטוס לימודי/מערכתי — נפרד מ-active שמייצג "קיים":
    #   active   — מורשה להזמין
    #   graduate — בוגר, ארכיון; אין הזמנות חדשות
    #   blocked  — חסום זמנית (הושעה משמעת/חוב)
    status = Column(String, default="active")
    created_at = Column(DateTime, default=datetime.utcnow)

    loans = relationship("LoanRequest", back_populates="student", foreign_keys="LoanRequest.student_id")
    approved_loans = relationship("LoanRequest", back_populates="approved_by_user", foreign_keys="LoanRequest.approved_by")


class Equipment(Base):
    __tablename__ = "equipment"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)  # שם למחסן (פנימי)
    display_name_student = Column(String, nullable=True)  # אם הוגדר — שם שמופיע לסטודנט (לפריטים כפולים)
    category = Column(String, nullable=False)  # קטגוריה ראשית
    tags = Column(Text, nullable=True)  # קטגוריות נוספות מופרדות בפסיק ("סאונד,מצלמה") — לפריטים בין-קטגוריאליים
    quantity = Column(Integer, default=1)
    insured = Column(Boolean, default=False)
    price = Column(Float, default=0.0)
    location = Column(String, nullable=True)
    manufacturer = Column(String, nullable=True)
    model_name = Column(String, nullable=True)
    tag_id = Column(String, nullable=True)
    image_url = Column(String, nullable=True)
    notes = Column(Text, nullable=True)
    # שיוך לשנה (טווח — legacy) — משמש כברירת מחדל אם allowed_years ריק
    min_year = Column(Integer, default=1)
    max_year = Column(Integer, default=4)
    # רשימת שנים מותרות ("1,3" = שנה א׳+ג׳; ריק = לפי min_year/max_year)
    allowed_years = Column(String, nullable=True)
    # "מוצר מפתח" — הגבלת מלאי קשיחה (מצלמה/זום). שאר הציוד (שקי חול) — אין הגבלה
    is_key_product = Column(Boolean, default=False)
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    kit_items = relationship("KitItem", back_populates="equipment")


class Kit(Base):
    __tablename__ = "kits"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    display_name_student = Column(String, nullable=True)  # שם לסטודנט — מקבץ כמה ערכות לשורה אחת
    name_en = Column(String, nullable=True)
    description = Column(Text, nullable=True)
    category = Column(String, nullable=False)
    allowed_years = Column(String, nullable=True)  # רשימת מזהי שנים/מסלולים "1,3,7"; ריק = לפי min/max
    min_year = Column(Integer, default=1)
    max_year = Column(Integer, default=4)
    image_url = Column(String, nullable=True)
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    items = relationship("KitItem", back_populates="kit")
    loans = relationship("LoanRequest", back_populates="kit")


class KitItem(Base):
    __tablename__ = "kit_items"

    id = Column(Integer, primary_key=True, index=True)
    kit_id = Column(Integer, ForeignKey("kits.id"), nullable=False)
    equipment_id = Column(Integer, ForeignKey("equipment.id"), nullable=True)  # nullable כדי לאפשר פריט חופשי
    custom_name = Column(String, nullable=True)  # שם טקסט חופשי לפריט שלא ברשימת ציוד
    quantity_needed = Column(Integer, default=1)

    kit = relationship("Kit", back_populates="items")
    equipment = relationship("Equipment", back_populates="kit_items")


class LoanRequest(Base):
    __tablename__ = "loan_requests"

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    # אחד מהשניים חייב להיות מאוכלס: kit_id (השאלת ערכה) או equipment_id (פריט בודד)
    kit_id = Column(Integer, ForeignKey("kits.id"), nullable=True)
    equipment_id = Column(Integer, ForeignKey("equipment.id"), nullable=True)
    quantity = Column(Integer, default=1)  # רלוונטי בעיקר ל-equipment_id (כמה פריטים)
    batch_id = Column(String, nullable=True, index=True)  # מקבץ של השאלות שנשלחו ביחד (UUID)
    status = Column(String, default="pending")  # pending/approved/active/returned/rejected/cancelled
    requested_at = Column(DateTime, default=datetime.utcnow)
    loan_date = Column(DateTime, nullable=True)
    due_date = Column(DateTime, nullable=True)
    return_date = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)
    manager_notes = Column(Text, nullable=True)
    approved_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    preferred_date = Column(DateTime, nullable=True)

    student = relationship("User", back_populates="loans", foreign_keys=[student_id])
    approved_by_user = relationship("User", back_populates="approved_loans", foreign_keys=[approved_by])
    kit = relationship("Kit", back_populates="loans")
    equipment = relationship("Equipment", foreign_keys=[equipment_id])


class ActivityLog(Base):
    """לוג פעולות אדמיניסטרטיביות במערכת.
    כל אישור/דחיה/החזרה/יצירת ציוד מתועדים כאן."""
    __tablename__ = "activity_log"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    action = Column(String, nullable=False)  # e.g. 'loan.approved', 'loan.rejected', 'loan.returned', 'equipment.created'
    entity_type = Column(String, nullable=True)  # 'loan', 'equipment', 'kit', 'user'
    entity_id = Column(Integer, nullable=True)
    description = Column(Text, nullable=True)  # human-readable text in Hebrew
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    user = relationship("User", foreign_keys=[user_id])


class Notification(Base):
    """התראות בתוך האפליקציה — מופנות למשתמש."""
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    type = Column(String, nullable=False)  # 'order_approved' / 'order_rejected' / 'order_closed' / 'new_order' / 'order_overdue'
    title = Column(String, nullable=False)
    body = Column(Text, nullable=True)
    link = Column(String, nullable=True)  # frontend route, e.g. '/student/orders'
    is_read = Column(Boolean, default=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    user = relationship("User", foreign_keys=[user_id])


class Order(Base):
    """הזמנה = יחידת בקשת השאלה אחת. מכילה מספר OrderItem (ערכות/פריטים).
    המודל החדש שמחליף את LoanRequest — כל הפריטים תחת הזמנה אחת.
    סטטוסים: pending / approved / active / closed / cancelled / rejected.
    עריכה: כל עוד הסטטוס לא closed/cancelled/rejected — גם הסטודנט וגם המנהל יכולים לערוך פריטים, להוסיף ולהסיר."""
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    status = Column(String, default="pending", index=True)
    requested_at = Column(DateTime, default=datetime.utcnow)
    preferred_date = Column(DateTime, nullable=True)
    loan_date = Column(DateTime, nullable=True)   # תאריך התחלת השאלה (מ-)
    due_date = Column(DateTime, nullable=True)    # תאריך החזרה (עד-)
    closed_at = Column(DateTime, nullable=True)   # מתי נסגרה ההזמנה (סופית)
    close_result = Column(String, nullable=True)  # 'ok' = סגור תקין, 'gap' = סגור עם פער
    terms_accepted_at = Column(DateTime, nullable=True)  # מתי הסטודנט חתם ואישר את תקנון המחסן
    # שדות הפקה — שם, אנשי צוות (JSON)
    production_name = Column(String, nullable=True)
    crew = Column(Text, nullable=True)            # JSON array: [{"name": "...", "role": "..."}]
    notes = Column(Text, nullable=True)           # הערות סטודנט
    manager_notes = Column(Text, nullable=True)   # הערות מנהל
    approved_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    closed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    last_modified_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    student = relationship("User", foreign_keys=[student_id])
    approved_by_user = relationship("User", foreign_keys=[approved_by])
    closed_by_user = relationship("User", foreign_keys=[closed_by])
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")


class OrderItem(Base):
    """פריט בהזמנה. או ערכה (kit_id) או פריט בודד (equipment_id).
    שלוש כמויות מסוכרנות:
      - quantity         : מה הסטודנט ביקש (הוזמן)
      - quantity_issued  : מה המחסן הקצה / יצא בפועל לסטודנט
      - quantity_returned: מה הוחזר פיזית למחסן
    סימון צבע ב-UI כשהיצא ≠ הוזמן.
    """
    __tablename__ = "order_items"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False, index=True)
    kit_id = Column(Integer, ForeignKey("kits.id"), nullable=True)
    equipment_id = Column(Integer, ForeignKey("equipment.id"), nullable=True)
    # אם השורה נוצרה מפריסת ערכה — מזהה הערכה. None = הוזמן כפריט בודד.
    from_kit_id = Column(Integer, ForeignKey("kits.id"), nullable=True)
    quantity = Column(Integer, default=1)
    # null = "טרם נקבע"; 0 = "המנהל סימן במפורש שלא יצא/חזר" (ייחשב כפער)
    quantity_issued = Column(Integer, nullable=True)
    quantity_returned = Column(Integer, nullable=True)
    returned_at = Column(DateTime, nullable=True)    # תאימות אחורה
    added_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    added_at = Column(DateTime, default=datetime.utcnow)

    order = relationship("Order", back_populates="items")
    kit = relationship("Kit", foreign_keys=[kit_id])
    from_kit = relationship("Kit", foreign_keys=[from_kit_id])
    equipment = relationship("Equipment", foreign_keys=[equipment_id])
    added_by_user = relationship("User", foreign_keys=[added_by])


class StudyYear(Base):
    """שנת לימוד / מסלול (שנה א', שלוחה חרדית, תסריטאות, בוגרים...). המזהה נשמר ב-users.year."""
    __tablename__ = "study_years"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    sort_order = Column(Integer, default=0)
    active = Column(Boolean, default=True)


class Setting(Base):
    """הגדרות מערכת פשוטות (key/value) — למשל קישור לתקנון המחסן."""
    __tablename__ = "settings"

    key = Column(String, primary_key=True)
    value = Column(Text, nullable=True)
