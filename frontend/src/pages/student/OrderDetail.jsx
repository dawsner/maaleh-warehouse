import React, { useState, useEffect, useMemo, useRef } from 'react'
import { useParams, Link, useNavigate } from 'react-router-dom'
import { ordersAPI, kitsAPI, equipmentAPI, settingsAPI, ORDER_STATUS_META, CREW_ROLES } from '../../api'
import { format } from 'date-fns'
import OrderItems from '../../components/OrderItems'

const fmtDateTime = (d) => d ? format(new Date(d), 'dd/MM/yyyy HH:mm') : '—'
const fmtDate = (d) => d ? format(new Date(d), 'dd/MM/yyyy') : '—'

// המרת ISO לערך של datetime-local input (YYYY-MM-DDTHH:mm)
const toLocalInput = (iso) => {
  if (!iso) return ''
  const d = new Date(iso)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

const EDITABLE = new Set(['draft', 'pending', 'ready', 'checked_out', 'returned'])
const TABS = [
  { key: 'catalog', label: '🎒📦 קטלוג — ערכות וציוד' },
  { key: 'order',   label: '📋 בהזמנה' },
]

/**
 * Input של כמות עם debounce + accent (צבע) + allowEmpty (לעמודות יצא/חזר).
 */
// מיון לפי קטגוריה ואז שם (עברית)
const _byCat = (a, b) => (a.category || '').localeCompare(b.category || '', 'he') || (a.name || '').localeCompare(b.name || '', 'he')
const _lineCat = (it) => it.kit?.category || it.equipment?.category || ''
const _lineName = (it) => it.kit?.name || it.equipment?.name || ''
const _byLineCat = (a, b) => _lineCat(a).localeCompare(_lineCat(b), 'he') || _lineName(a).localeCompare(_lineName(b), 'he')

function QtyInput({ value, max, onChange, disabled, accent = 'requested', allowEmpty = false }) {
  const toLocal = (v) => (v === null || v === undefined) ? (allowEmpty ? '' : 0) : v
  const [local, setLocal] = useState(toLocal(value))
  const timeoutRef = useRef(null)
  useEffect(() => { setLocal(toLocal(value)) }, [value])

  const handleChange = (v) => {
    if (v === '' && allowEmpty) {
      setLocal('')
      if (timeoutRef.current) clearTimeout(timeoutRef.current)
      timeoutRef.current = setTimeout(() => onChange && onChange(null), 400)
      return
    }
    const n = Math.max(0, Math.min(max ?? 9999, parseInt(v) || 0))
    setLocal(n)
    if (timeoutRef.current) clearTimeout(timeoutRef.current)
    timeoutRef.current = setTimeout(() => onChange && onChange(n), 400)
  }

  const isEmpty = local === '' || local === null || local === undefined
  const colors = {
    requested: local > 0 ? 'bg-sky-50 border-sky-300 text-sky-700' : 'bg-white border-slate-200 text-slate-400',
    match:     'bg-emerald-100 border-emerald-500 text-emerald-800 font-extrabold',
    gap:       'bg-rose-100 border-rose-500 text-rose-800 ring-2 ring-rose-300 font-extrabold',
    empty:     'bg-white border-slate-200 text-slate-300',
    issued:    local > 0 ? 'bg-orange-50 border-orange-300 text-orange-700' : 'bg-white border-slate-200 text-slate-300',
    returned:  local > 0 ? 'bg-emerald-50 border-emerald-300 text-emerald-700' : 'bg-white border-slate-200 text-slate-300',
  }
  return (
    <input
      type="number"
      min={0}
      max={max ?? undefined}
      value={isEmpty ? '' : local}
      placeholder={allowEmpty ? '—' : '0'}
      onChange={e => handleChange(e.target.value)}
      onBlur={() => { if (timeoutRef.current && onChange) { clearTimeout(timeoutRef.current); onChange(isEmpty && allowEmpty ? null : local) } }}
      disabled={disabled}
      className={`w-16 text-center font-bold rounded-lg border py-1.5 text-sm ${colors[accent]} ${disabled ? 'opacity-60' : ''}`}
    />
  )
}

/**
 * עורך אנשי צוות — 7 תפקידי ליבה.
 * תפקיד = שם תפקיד בעמודה אחת (קבוע), שם בעל התפקיד בעמודה הבאה.
 * שמירת רווחים מתבצעת ע״י דחיפת ה-name כמו שהוא; טרים רק על-ידי השרת בעת שמירה.
 */
function CrewEditor({ crew, onChange, disabled }) {
  const byRole = useMemo(() => {
    const m = {}
    ;(crew || []).forEach(c => {
      if (c?.role) m[c.role] = c.name || ''
    })
    return m
  }, [crew])

  const setName = (role, name) => {
    const newList = []
    CREW_ROLES.forEach(r => {
      const v = r === role ? name : (byRole[r] || '')
      // לא לעשות trim כאן — אחרת רווחים מאמצע מילים נמחקים בזמן הקלדה.
      // נשמר רק אם יש משהו לא-ריק.
      if (v && v.trim()) newList.push({ role: r, name: v })
    })
    onChange(newList)
  }

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
      {CREW_ROLES.map(role => (
        <div key={role} className="flex items-center gap-2 bg-slate-50 rounded-lg p-2">
          <span className="text-xs font-semibold text-slate-600 w-28 flex-shrink-0">{role}</span>
          <input
            type="text"
            value={byRole[role] || ''}
            onChange={e => setName(role, e.target.value)}
            placeholder="שם"
            disabled={disabled}
            className="flex-1 border border-slate-200 rounded-md px-2 py-1 text-sm bg-white"
          />
        </div>
      ))}
    </div>
  )
}

export default function OrderDetail() {
  const { id } = useParams()
  const navigate = useNavigate()
  const [order, setOrder] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [savingDetails, setSavingDetails] = useState(false)
  const [tab, setTab] = useState('order')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [search, setSearch] = useState('')
  const [allKits, setAllKits] = useState([])
  const [allEquipment, setAllEquipment] = useState([])
  const [availability, setAvailability] = useState({ equipment: {}, kits: {} })
  const [termsOk, setTermsOk] = useState(false)
  const [termsUrl, setTermsUrl] = useState('')
  useEffect(() => { settingsAPI.get().then(r => setTermsUrl(r.data.terms_url || '')).catch(() => {}) }, [])

  // שדות הזמנה (לשמירה)
  const [draft, setDraft] = useState({
    production_name: '',
    notes: '',
    loan_date: '',
    due_date: '',
    crew: [],
  })

  /**
   * טעינת ההזמנה.
   * silent=true (פולינג): טוען את ה-order, אבל לא דורס את draft של המשתמש כדי לא לאבד הקלדה באמצע.
   * silent=false (טעינה ראשונית): מאתחל גם את draft.
   */
  const load = async (silent = false, resetDraft = false) => {
    if (!silent) setLoading(true)
    try {
      const res = await ordersAPI.getOne(id)
      setOrder(res.data)
      if (!silent || resetDraft) {
        setDraft({
          production_name: res.data.production_name || '',
          notes: res.data.notes || '',
          loan_date: toLocalInput(res.data.loan_date),
          due_date: toLocalInput(res.data.due_date),
          crew: res.data.crew || [],
        })
      }
    } catch (e) {
      setError(e.response?.data?.detail || 'שגיאה בטעינה')
    } finally { if (!silent) setLoading(false) }
  }

  useEffect(() => { load() }, [id])
  useEffect(() => {
    Promise.all([
      kitsAPI.getAll().then(r => r.data).catch(() => []),
      equipmentAPI.getAll().then(r => r.data).catch(() => []),
    ]).then(([k, e]) => { setAllKits(k); setAllEquipment(e.filter(x => x.active)) })
  }, [])

  // polling
  useEffect(() => {
    const intervalId = setInterval(() => load(true), 15000)
    const onFocus = () => load(true)
    window.addEventListener('focus', onFocus)
    return () => { clearInterval(intervalId); window.removeEventListener('focus', onFocus) }
  }, [id])

  // טעינת זמינות לטווח התאריכים שבחר הסטודנט
  useEffect(() => {
    if (draft.loan_date && draft.due_date) {
      ordersAPI.checkAvailability(
        new Date(draft.loan_date).toISOString(),
        new Date(draft.due_date).toISOString()
      ).then(r => setAvailability(r.data)).catch(() => {})
    }
  }, [draft.loan_date, draft.due_date])

  const editable = order && EDITABLE.has(order.status)

  // ערכה שנפרסה לשורות: מזוהה לפי from_kit_id (או kit_id בהזמנות ישנות). ערכה = כמות 1.
  const itemsByKit = useMemo(() => {
    const m = {}
    order?.items.forEach(it => {
      const k = it.from_kit_id || it.kit_id
      if (k && !it.returned_at) m[k] = { id: it.id, quantity: 1 }
    })
    return m
  }, [order])
  // פריטים שהוזמנו לבד בלבד (לא שורות שהגיעו מערכה)
  const itemsByEquipment = useMemo(() => {
    const m = {}
    order?.items.forEach(it => { if (it.equipment_id && !it.from_kit_id) m[it.equipment_id] = it })
    return m
  }, [order])
  const kitName = (kid) => (allKits.find(k => k.id === kid) || {}).name || 'ערכה'

  const filteredKits = useMemo(() => {
    const _f = () => {
    let list = allKits
    if (categoryFilter) list = list.filter(k => k.category === categoryFilter)
    if (!search) return list
    const q = search.toLowerCase()
    return list.filter(k => k.name.toLowerCase().includes(q) || (k.category||'').toLowerCase().includes(q))
    }
    return [...(_f() || [])].sort(_byCat)
  }, [allKits, search, categoryFilter])

  const filteredEq = useMemo(() => {
    const _f = () => {
    let list = allEquipment
    if (categoryFilter) list = list.filter(e => e.category === categoryFilter)
    if (!search) return list
    const q = search.toLowerCase()
    return list.filter(e =>
      e.name.toLowerCase().includes(q) ||
      (e.category||'').toLowerCase().includes(q) ||
      (e.manufacturer||'').toLowerCase().includes(q) ||
      (e.tag_id||'').toLowerCase().includes(q)
    )
    }
    return [...(_f() || [])].sort(_byCat)
  }, [allEquipment, search, categoryFilter])

  // רשימת כל הקטגוריות (משתי הרשימות) — לסינון
  const allCategories = useMemo(() => {
    const set = new Set()
    ;[...allKits, ...allEquipment].forEach(x => x.category && set.add(x.category))
    return Array.from(set).sort()
  }, [allKits, allEquipment])

  // האם יש תאריכים תקינים?
  const hasDates = !!(draft.loan_date && draft.due_date)

  const saveDetails = async () => {
    setSavingDetails(true)
    try {
      // סינון שורות צוות ריקות (שם חובה ל-pydantic)
      const cleanCrew = (draft.crew || []).filter(c => (c.name || '').trim())
      await ordersAPI.update(id, {
        production_name: draft.production_name || null,
        notes: draft.notes || null,
        loan_date: draft.loan_date ? new Date(draft.loan_date).toISOString() : null,
        due_date: draft.due_date ? new Date(draft.due_date).toISOString() : null,
        crew: cleanCrew,
      })
      await load(true, true)  // resetDraft אחרי שמירה כדי לסנכרן עם השרת
      alert('הפרטים נשמרו בהצלחה ✓')
    } catch (e) {
      const detail = e.response?.data?.detail
      alert(typeof detail === 'string' ? detail : (detail?.message || JSON.stringify(detail) || 'שגיאה בשמירה'))
    } finally { setSavingDetails(false) }
  }

  /** משנה כמות של פריט/ערכה — אם 0, מסיר; אם חדש, מוסיף; אם קיים, מעדכן */
  // שורה שהגיעה מערכה — עדכון ישיר של השורה (0 = הסרת החלק הזה בלבד)
  const setLineQty = async (line, qty) => {
    try {
      if (qty <= 0) await ordersAPI.removeItem(id, line.id)
      else if (qty !== line.quantity) await ordersAPI.updateItem(id, line.id, { quantity: qty })
      load(true)
    } catch (e) { alert(e.response?.data?.detail || 'שגיאה') }
  }

  const setItemQty = async (type, refId, qty) => {
    const existing = type === 'kit' ? itemsByKit[refId] : itemsByEquipment[refId]
    try {
      if (type === 'kit') {
        // ערכה: הוספה או הסרה שלמה בלבד
        if (qty <= 0 && existing) await ordersAPI.removeKit(id, refId)
        else if (qty > 0 && !existing) await ordersAPI.addItem(id, { kit_id: refId, quantity: 1 })
        load(true)
        return
      }
      if (qty <= 0 && existing) {
        await ordersAPI.removeItem(id, existing.id)
      } else if (qty > 0 && !existing) {
        await ordersAPI.addItem(id, {
          [type === 'kit' ? 'kit_id' : 'equipment_id']: refId,
          quantity: qty,
        })
      } else if (qty > 0 && existing && existing.quantity !== qty) {
        await ordersAPI.updateItem(id, existing.id, { quantity: qty })
      }
      load(true)
    } catch (e) {
      alert(e.response?.data?.detail || 'שגיאה')
    }
  }

  const handleCancel = async () => {
    if (!confirm('האם לבטל את ההזמנה?')) return
    try { await ordersAPI.cancel(id); navigate('/student/orders') }
    catch (e) { alert(e.response?.data?.detail || 'שגיאה') }
  }

  if (loading) return <div className="flex items-center justify-center h-64"><div className="spinner" /></div>
  if (error || !order) return (
    <div className="space-y-4" dir="rtl">
      <div className="bg-red-50 border border-red-200 rounded-xl p-4 text-red-700">{error || 'הזמנה לא נמצאה'}</div>
      <Link to="/student/orders" className="text-primary-600 hover:underline">‹ חזרה להזמנות</Link>
    </div>
  )

  const statusMeta = ORDER_STATUS_META[order.status] || { label: order.status, color: 'bg-slate-100' }

  return (
    <div className="space-y-6" dir="rtl">
      {/* Header — sticky כדי שכפתורי הפעולה תמיד נגישים */}
      <div className="sticky top-0 z-20 bg-slate-50/95 backdrop-blur -mx-4 px-4 pt-3 pb-3 border-b border-slate-200 flex items-start justify-between gap-3 flex-wrap">
        <div>
          <Link to="/student/orders" className="text-sm text-slate-500 hover:text-slate-700">‹ חזרה להזמנות</Link>
          <h1 className="text-xl sm:text-2xl font-extrabold text-slate-800 mt-1 flex items-center gap-2 flex-wrap">
            הזמנה #{order.id}
            <span className={`text-xs font-bold px-2 py-1 rounded-lg ${statusMeta.color}`}>{statusMeta.label}</span>
            {order.is_overdue && (
              <span className="text-[10px] bg-rose-100 text-rose-700 px-2 py-0.5 rounded font-bold">
                ⚠️ באיחור {order.days_overdue} ימים
              </span>
            )}
          </h1>
        </div>
        {order.status === 'draft' && (
          <button
            onClick={async () => {
              if (!order.items?.length) { alert('הוסף לפחות פריט אחד לפני שליחה'); return }
              try { await ordersAPI.submit(id); load(true, true) }
              catch (e) { alert(e.response?.data?.detail || 'שגיאה') }
            }}
            className="bg-primary-600 hover:bg-primary-700 text-white font-bold px-5 py-2.5 rounded-xl text-sm shadow-md"
          >
            📨 שלח למחסן
          </button>
        )}
        {order.status === 'pending' && (
          <button onClick={handleCancel} className="bg-red-50 hover:bg-red-100 text-red-600 text-sm font-bold px-4 py-2 rounded-xl">
            בטל הזמנה
          </button>
        )}
      </div>

      {order.status === 'draft' && (
        <div className="bg-amber-50 border-2 border-amber-300 rounded-xl px-4 py-3 text-sm text-amber-900 flex items-center justify-between gap-3 flex-wrap">
          <div>
            <strong>📝 טיוטה — לא נשלח עדיין למחסן.</strong> מלא את הפרטים, הוסף פריטים, ולחץ "שלח למחסן" (למעלה).
          </div>
        </div>
      )}
      {order.status === 'pending' && (
        <div className="bg-amber-50 border border-amber-200 rounded-xl px-4 py-3 text-sm text-amber-800">
          <strong>⏳ ההזמנה בטיפול במחסן.</strong> המנהל מטפל — עוד אפשר לערוך פרטים והפריטים.
        </div>
      )}
      {order.status === 'ready' && (
        <div className="bg-blue-50 border-2 border-blue-300 rounded-xl px-4 py-3 text-sm text-blue-900 flex items-center justify-between gap-3 flex-wrap">
          <div>
            <strong>🎒 הציוד מוכן לאיסוף!</strong> כשתגיע למחסן לקחת — סמן את התקנון ולחץ "אני חותם".
          </div>
          <div className="flex items-center gap-3 flex-wrap">
            <label className="flex items-center gap-2 cursor-pointer bg-white border border-blue-200 rounded-lg px-3 py-2">
              <input type="checkbox" checked={termsOk} onChange={e => setTermsOk(e.target.checked)} className="w-4 h-4" />
              <span>
                קראתי ואני מסכים ל{termsUrl
                  ? <a href={termsUrl} target="_blank" rel="noreferrer" className="underline font-bold text-blue-700">תקנון המחסן ↗</a>
                  : <span className="font-bold">תקנון המחסן</span>}
              </span>
            </label>
            <button
              disabled={!termsOk}
              onClick={async () => {
                if (!confirm('אישור: אני מאשר שקיבלתי את הציוד מהמחסן')) return
                try { await ordersAPI.checkOut(id, true); load(true, true) }
                catch (e) { alert(e.response?.data?.detail || 'שגיאה') }
              }}
              className="bg-green-600 hover:bg-green-700 text-white font-bold px-4 py-2 rounded-xl text-sm shadow-sm disabled:opacity-40 disabled:cursor-not-allowed"
            >
              ✍️ אני חותם
            </button>
          </div>
        </div>
      )}
      {order.status === 'checked_out' && (
        <div className="bg-green-50 border border-green-200 rounded-xl px-4 py-3 text-sm text-green-800">
          <strong>✓ הציוד אצלך.</strong> כשתחזיר למחסן — הם יסמנו כאן.
        </div>
      )}
      {order.status === 'returned' && (
        <div className="bg-purple-50 border border-purple-200 rounded-xl px-4 py-3 text-sm text-purple-800">
          <strong>🔄 ההזמנה חזרה למחסן.</strong> ממתינים לסגירה סופית.
        </div>
      )}
      {order.status === 'closed' && order.close_result && (
        <div className={`rounded-xl px-4 py-3 text-sm font-bold border ${order.close_result === 'gap' ? 'bg-rose-50 border-rose-300 text-rose-800' : 'bg-emerald-50 border-emerald-300 text-emerald-800'}`}>
          {order.close_result === 'gap' ? '🔴 ההזמנה נסגרה עם פער — לא כל הציוד חזר' : '🟢 ההזמנה נסגרה תקין'}
        </div>
      )}
      {!editable && (
        <div className="bg-slate-50 border border-slate-200 rounded-xl px-4 py-3 text-sm text-slate-600 flex items-center justify-between gap-3 flex-wrap">
          <span>הזמנה זו נסגרה / בוטלה — לא ניתן לערוך.</span>
          {order.status === 'cancelled' && (
            <button onClick={async () => {
              try { await ordersAPI.reopen(id); load(true, true) } catch (e) { alert(e.response?.data?.detail || 'שגיאה') }
            }} className="bg-white border border-slate-300 hover:bg-slate-100 text-slate-700 font-bold px-3 py-1.5 rounded-lg text-xs">
              ↩ החזר את ההזמנה לטיוטה
            </button>
          )}
        </div>
      )}
      {order.terms_accepted_at && (
        <p className="text-xs text-slate-500">✍️ חתמת ואישרת את תקנון המחסן ב-{fmtDateTime(order.terms_accepted_at)}</p>
      )}

      {/* פרטי הפקה */}
      <div className="bg-white rounded-2xl border border-slate-100 p-5 space-y-4">
        <h2 className="font-bold text-slate-800">פרטי הפקה</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-sm font-semibold text-slate-700 mb-1">שם הפקה</label>
            <input
              type="text"
              value={draft.production_name}
              onChange={e => setDraft(d => ({ ...d, production_name: e.target.value }))}
              disabled={!editable}
              placeholder="למשל: 'בין הים לעיר'"
              className="w-full border border-slate-200 rounded-xl px-3 py-2.5 text-sm"
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-sm font-semibold text-slate-700 mb-1">תאריך + שעה מ-</label>
              <input
                type="datetime-local"
                value={draft.loan_date}
                onChange={e => setDraft(d => ({ ...d, loan_date: e.target.value }))}
                disabled={!editable}
                className="w-full border border-slate-200 rounded-xl px-3 py-2.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-sm font-semibold text-slate-700 mb-1">תאריך + שעה עד-</label>
              <input
                type="datetime-local"
                value={draft.due_date}
                onChange={e => setDraft(d => ({ ...d, due_date: e.target.value }))}
                disabled={!editable}
                min={draft.loan_date}
                className="w-full border border-slate-200 rounded-xl px-3 py-2.5 text-sm"
              />
            </div>
          </div>
        </div>

        <div>
          <label className="block text-sm font-semibold text-slate-700 mb-1">אנשי צוות</label>
          <CrewEditor crew={draft.crew} onChange={c => setDraft(d => ({ ...d, crew: c }))} disabled={!editable} />
        </div>

        <div>
          <label className="block text-sm font-semibold text-slate-700 mb-1">הערות</label>
          <textarea
            rows={2}
            value={draft.notes}
            onChange={e => setDraft(d => ({ ...d, notes: e.target.value }))}
            disabled={!editable}
            placeholder="פרויקט, הקשר, מטרת השאלה..."
            className="w-full border border-slate-200 rounded-xl px-3 py-2.5 text-sm resize-none"
          />
        </div>

        {editable && (
          <button
            onClick={saveDetails}
            disabled={savingDetails}
            className="bg-primary-600 hover:bg-primary-700 text-white font-bold px-5 py-2 rounded-xl text-sm disabled:opacity-60"
          >
            {savingDetails ? 'שומר...' : '💾 שמור פרטי הפקה'}
          </button>
        )}
      </div>

      {/* הערות מנהל */}
      {order.manager_notes && (
        <div className="bg-blue-50 border border-blue-200 rounded-xl p-4">
          <div className="text-xs text-blue-500 font-bold mb-1">הערות מנהל</div>
          <p className="text-sm text-blue-900">{order.manager_notes}</p>
        </div>
      )}

      {/* פריטים — טבלה משותפת */}
      <OrderItems role="student" order={order} allKits={allKits} allEquipment={allEquipment}
        availability={availability} editable={editable} hasDates={hasDates} load={load} />
    </div>
  )
}
