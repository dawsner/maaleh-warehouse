import React, { useState, useEffect, useMemo, useRef } from 'react'
import { ordersAPI } from '../api'

/*
 * טבלת פריטי ההזמנה — משותפת לסטודנט ולמחסן.
 * שתי לשוניות: "רשימת ציוד להזמנה" (קטלוג) ו"בהזמנה".
 *
 * סטודנט: רואה שמות תצוגה בלבד. ערכות/פריטים עם אותו שם תצוגה מקובצים לשורה אחת;
 *          בהזמנה המערכת בוחרת אוטומטית ערכה/פריט פנוי מהקבוצה.
 * מחסן:   רואה ערכות/פריטים ספציפיים, יכול להחליף איזו ערכה/פריט יוצא בפועל,
 *          ולהוסיף ישר לעמודת "יצא" מתוך הרשימה.
 */

// ---------- עזר ----------
const norm = (x) => String(x || '').toLowerCase().replace(/["'״׳\-_.,()/\\]/g, ' ')
const words = (q) => norm(q).split(/\s+/).filter(Boolean)
// חיפוש סלחני: כל מילה שהוקלדה צריכה להופיע איפשהו (בכל סדר). "canon c80" ימצא "Canon EOS C80"
const matchAll = (ws, parts) => {
  if (!ws.length) return true
  const hay = norm(parts.filter(Boolean).join(' '))
  return ws.every(w => hay.includes(w))
}
const heCmp = (a, b) => String(a || '').localeCompare(String(b || ''), 'he')
const dispEq = (e) => (e?.display_name_student || '').trim() || e?.name || 'פריט'
// שם הערכה בלי קוד המחסן בסוגריים: "מצלמה Canon EOS 1200D (DSLR3)" → "מצלמה Canon EOS 1200D".
// כך כל הערכות מאותו דגם מתקבצות אוטומטית לשורה אחת אצל הסטודנט (גם בלי להגדיר "שם לסטודנט").
export const kitBaseName = (name) => String(name || '').replace(/\s*\([^()]*\)\s*$/, '').replace(/\s*#\s*\d+\s*$/, '').trim() || name
export const dispKit = (k) => (k?.display_name_student || '').trim() || kitBaseName(k?.name) || 'ערכה'

// תגית ערכה אחידה בכל המערכת (במקום אימוג'י מבלבלים)
export const KitTag = ({ n }) => (
  <span className="text-[10px] font-bold bg-violet-100 text-violet-700 px-1.5 py-0.5 rounded ml-1.5 align-middle whitespace-nowrap">
    ערכה{n ? ` · ${n} פריטים` : ''}
  </span>
)

// מעבר בין שורות באותה עמודה (Enter / חצים)
function moveFocus(el, dir) {
  const col = el.dataset.col
  if (!col) return
  const all = [...document.querySelectorAll(`input[data-col="${col}"]`)].filter(x => !x.disabled)
  const i = all.indexOf(el)
  const t = all[i + dir]
  if (t) { t.focus(); t.select() }
}

export function QtyInput({ value, max, onChange, disabled, accent = 'requested', allowEmpty = false, col }) {
  const toLocal = (v) => (v === null || v === undefined) ? (allowEmpty ? '' : 0) : v
  const [local, setLocal] = useState(toLocal(value))
  const timeoutRef = useRef(null)
  const localRef = useRef(local)
  useEffect(() => { if (!timeoutRef.current) { setLocal(toLocal(value)); localRef.current = toLocal(value) } }, [value])

  const fire = (v) => { timeoutRef.current = null; onChange && onChange(v) }
  const flush = () => {
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current)
      const v = localRef.current
      fire(v === '' && allowEmpty ? null : v)
    }
  }
  const handleChange = (v) => {
    if (v === '' && allowEmpty) {
      setLocal(''); localRef.current = ''
      if (timeoutRef.current) clearTimeout(timeoutRef.current)
      timeoutRef.current = setTimeout(() => fire(null), 500)
      return
    }
    const n = Math.max(0, Math.min(max ?? 9999, parseInt(v) || 0))
    setLocal(n); localRef.current = n
    if (timeoutRef.current) clearTimeout(timeoutRef.current)
    timeoutRef.current = setTimeout(() => fire(n), 500)
  }
  const onKeyDown = (e) => {
    if (e.key === 'Enter' || e.key === 'ArrowDown') { e.preventDefault(); flush(); moveFocus(e.target, 1) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); flush(); moveFocus(e.target, -1) }
  }

  const isEmpty = local === '' || local === null || local === undefined
  const colors = {
    requested: local > 0 ? 'bg-sky-50 border-sky-300 text-sky-700' : 'bg-white border-slate-200 text-slate-400',
    match: 'bg-emerald-100 border-emerald-500 text-emerald-800 font-extrabold',
    gap: 'bg-rose-100 border-rose-500 text-rose-800 ring-2 ring-rose-300 font-extrabold',
    empty: 'bg-white border-slate-200 text-slate-300',
  }
  return (
    <input
      type="number" min={0} max={max ?? undefined}
      data-col={col}
      value={isEmpty ? '' : local}
      placeholder={allowEmpty ? '—' : '0'}
      onChange={e => handleChange(e.target.value)}
      onKeyDown={onKeyDown}
      onFocus={e => e.target.select()}
      onBlur={flush}
      disabled={disabled}
      className={`w-16 text-center font-bold rounded-lg border py-1.5 text-sm ${colors[accent] || colors.requested} ${disabled ? 'opacity-50' : ''}`}
    />
  )
}

const accentIssued = (req, iss) => iss === null || iss === undefined ? 'empty' : (iss === req ? 'match' : 'gap')
const accentReturned = (iss, ret) => ret === null || ret === undefined ? 'empty' : (iss !== null && iss !== undefined && ret === iss ? 'match' : 'gap')
const sumOrNull = (arr, f) => arr.some(x => f(x) !== null && f(x) !== undefined) ? arr.reduce((s, x) => s + (f(x) || 0), 0) : null

const Arrow = ({ open, onClick }) => (
  <button type="button" onClick={onClick}
    className="w-6 h-6 inline-flex items-center justify-center rounded-md bg-slate-100 hover:bg-slate-200 text-slate-600 text-xs ml-1 align-middle"
    title={open ? 'סגור' : 'הצג פריטים'}>
    {open ? '▾' : '◂'}
  </button>
)

export default function OrderItems({ role, order, allKits, allEquipment, availability, editable, hasDates, load }) {
  const isAdmin = role === 'manager'
  const id = order.id
  const [tab, setTab] = useState('order')
  const [search, setSearch] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [open, setOpen] = useState(() => new Set())
  const [busy, setBusy] = useState(false)
  const toggle = (k) => setOpen(s => { const n = new Set(s); n.has(k) ? n.delete(k) : n.add(k); return n })
  // בלשונית "בהזמנה" ערכות פתוחות כברירת מחדל (רואים את כל הפריטים), בקטלוג — סגורות
  const isOpenKey = (k) => tab === 'order' ? !open.has(k) : open.has(k)

  const isDraft = order.status === 'draft'
  const canIssue = ['draft', 'pending', 'ready', 'checked_out'].includes(order.status)
  const canReturn = order.status === 'checked_out'

  const kitById = useMemo(() => Object.fromEntries(allKits.map(k => [k.id, k])), [allKits])
  const eqById = useMemo(() => Object.fromEntries(allEquipment.map(e => [e.id, e])), [allEquipment])

  // שורות ההזמנה
  const kitLines = useMemo(() => {
    const m = {}
    order.items.forEach(it => {
      const k = it.from_kit_id || it.kit_id
      if (k) (m[k] = m[k] || []).push(it)
    })
    return m
  }, [order])
  const directLines = useMemo(() => order.items.filter(it => it.equipment_id && !it.from_kit_id), [order])
  const directByEq = useMemo(() => {
    const m = {}
    directLines.forEach(it => { (m[it.equipment_id] = m[it.equipment_id] || []).push(it) })
    return m
  }, [directLines])

  // בלי תאריכים אין חישוב זמינות — לא חוסמים במסך (השרת אוכף כשיש תאריכים)
  const kitAv = (kid) => hasDates ? (availability.kits?.[kid]?.available ?? 0) : 1
  const eqInv = (eid) => hasDates ? (availability.equipment?.[eid] || {}) : {}
  const eqAv = (e) => eqInv(e.id).available ?? e.quantity ?? 0
  // רק מוצר מפתח מוגבל במלאי. כל השאר — אין בדיקת מלאי.
  const eqLimited = (e) => !!e.is_key_product
  const ownQty = (eid) => (directByEq[eid] || []).reduce((s, x) => s + (x.quantity || 0), 0)
  // כמה עוד אפשר להוסיף מפריט (בהזמנה שנשלחה — הזמינות כבר כוללת את מה שבהזמנה)
  const eqFree = (e) => Math.max(0, eqAv(e) - (isDraft ? ownQty(e.id) : 0))

  const ws = words(search)
  const allCategories = useMemo(() => {
    const s = new Set(); [...allKits, ...allEquipment].forEach(x => x.category && s.add(x.category))
    return [...s].sort(heCmp)
  }, [allKits, allEquipment])

  const run = async (fn) => {
    if (busy) return
    setBusy(true)
    try { await fn() } catch (e) {
      const d = e.response?.data?.detail
      alert(typeof d === 'string' ? d : (d?.message || 'שגיאה'))
    } finally { setBusy(false); load(true) }
  }

  // ---------- פעולות ----------
  const setKitInOrder = (kid, want) => run(async () => {
    const lines = kitLines[kid]
    if (want && !lines) { await ordersAPI.addItem(id, { kit_id: kid, quantity: 1 }); return }
    if (want && lines) {  // ערכה שנוספה ישר ל"יצא" (הוזמן 0) — מסמנים גם הוזמן
      for (const l of lines) if (!(l.quantity > 0)) await ordersAPI.updateItem(id, l.id, { quantity: Math.max(l.quantity_issued || 0, 1) })
      return
    }
    if (!want && lines) {
      // אם כבר יצא משהו — לא מוחקים, רק מאפסים "הוזמן" (כדי לא לאבד את סימון היציאה)
      if (isAdmin && lines.some(l => (l.quantity_issued || 0) > 0)) {
        for (const l of lines) await ordersAPI.updateItem(id, l.id, { quantity: 0 })
      } else {
        await ordersAPI.removeKit(id, kid)
      }
    }
  })
  // סטודנט: כמות של קבוצת ערכות (אותו שם תצוגה) — מוסיף/מסיר ערכות ספציפיות
  const setKitGroupQty = (members, n) => run(async () => {
    const inOrder = members.filter(k => kitLines[k.id])
    if (n > inOrder.length) {
      const free = members.filter(k => !kitLines[k.id] && kitAv(k.id) > 0)
      for (const k of free.slice(0, n - inOrder.length)) await ordersAPI.addItem(id, { kit_id: k.id, quantity: 1 })
    } else if (n < inOrder.length) {
      for (const k of inOrder.slice(n)) await ordersAPI.removeKit(id, k.id)
    }
  })
  // כמות פריט בודד (שורה ישירה אחת לכל פריט)
  const setEqQty = async (eid, n) => {
    const lines = directByEq[eid] || []
    const cur = lines.reduce((s, x) => s + (x.quantity || 0), 0)
    if (n === cur) return
    if (!lines.length) { if (n > 0) await ordersAPI.addItem(id, { equipment_id: eid, quantity: n }); return }
    const first = lines[0]
    const rest = n - (cur - (first.quantity || 0))
    if (rest <= 0 && !(isAdmin && (first.quantity_issued || 0) > 0)) await ordersAPI.removeItem(id, first.id)
    else await ordersAPI.updateItem(id, first.id, { quantity: Math.max(0, rest) })
  }
  // סטודנט: כמות של קבוצת פריטים (אותו שם תצוגה) — מחלק בין הפריטים לפי זמינות
  const setEqGroupQty = (members, n) => run(async () => {
    const cur = members.reduce((s, e) => s + ownQty(e.id), 0)
    let delta = n - cur
    if (delta > 0) {
      const sorted = [...members].sort((a, b) => ownQty(b.id) - ownQty(a.id))
      for (const e of sorted) {
        if (delta <= 0) break
        const room = eqLimited(e) ? eqFree(e) : delta
        const add = Math.min(room, delta)
        if (add > 0) { await setEqQty(e.id, ownQty(e.id) + add); delta -= add }
      }
    } else if (delta < 0) {
      for (const e of [...members].reverse()) {
        if (delta >= 0) break
        const have = ownQty(e.id)
        const take = Math.min(have, -delta)
        if (take > 0) { await setEqQty(e.id, have - take); delta += take }
      }
    }
  })
  const setIssued = (itemId, q) => run(() => ordersAPI.updateItem(id, itemId, { quantity_issued: q }))
  const setReturned = (itemId, q) => run(() => ordersAPI.updateItem(id, itemId, { quantity_returned: q }))
  const setLineQty = (line, q) => run(async () => {
    if (q <= 0 && !(isAdmin && (line.quantity_issued || 0) > 0)) await ordersAPI.removeItem(id, line.id)
    else await ordersAPI.updateItem(id, line.id, { quantity: q })
  })
  // מחסן: ערכה שלמה יצאה / חזרה
  const setKitIssued = (kid, on) => run(async () => {
    const lines = kitLines[kid]
    if (!lines) { if (on) await ordersAPI.addItem(id, { kit_id: kid, as_issued: true }); return }
    // "הכל יצא" — רק פריטים שעוד לא סומנו (כדי לא לדרוס פריט שהמחסן כבר הוריד כחסר)
    for (const l of lines) {
      if (on && l.quantity_issued !== null && l.quantity_issued !== undefined) continue
      await ordersAPI.updateItem(id, l.id, { quantity_issued: on ? Math.max(l.quantity || 0, 1) : 0 })
    }
    if (!on && lines.every(l => !(l.quantity > 0))) await ordersAPI.removeKit(id, kid)
  })
  const setKitReturned = (kid, on) => run(async () => {
    for (const l of (kitLines[kid] || [])) {
      if (on && (!(l.quantity_issued > 0) || (l.quantity_returned !== null && l.quantity_returned !== undefined))) continue
      await ordersAPI.updateItem(id, l.id, { quantity_returned: on ? (l.quantity_issued || 0) : 0 })
    }
  })
  // מחסן: יצא ישר מהרשימה (הוזמן=0)
  const setEqIssuedFromCatalog = (eid, q) => run(async () => {
    const lines = directByEq[eid] || []
    if (!lines.length) { if (q > 0) await ordersAPI.addItem(id, { equipment_id: eid, as_issued: true, quantity_issued: q }); return }
    const l = lines[0]
    if (!q && !(l.quantity > 0)) await ordersAPI.removeItem(id, l.id)
    else await ordersAPI.updateItem(id, l.id, { quantity_issued: q })
  })
  const swapKit = (oldId, newId) => run(() => ordersAPI.swapKit(id, oldId, newId))
  const swapItem = (itemId, newEqId) => run(() => ordersAPI.swapItem(id, itemId, newEqId))

  // ---------- קבוצות לסטודנט ----------
  const kitGroups = useMemo(() => {
    const m = {}
    allKits.forEach(k => { const key = dispKit(k); (m[key] = m[key] || []).push(k) })
    return m
  }, [allKits])
  const eqGroups = useMemo(() => {
    const m = {}
    allEquipment.forEach(e => { const key = dispEq(e); (m[key] = m[key] || []).push(e) })
    return m
  }, [allEquipment])

  // ---------- שורות קטלוג ----------
  const catalogRows = useMemo(() => {
    const rows = []
    const catOk = (c) => !categoryFilter || c === categoryFilter
    if (isAdmin) {
      allKits.forEach(k => {
        if (!catOk(k.category)) return
        const parts = (k.items || []).map(i => i.equipment?.name || i.custom_name)
        if (!matchAll(ws, [k.name, k.display_name_student, k.category, ...parts])) return
        rows.push({ type: 'kit', key: 'k' + k.id, name: k.name, category: k.category, kit: k })
      })
      allEquipment.forEach(e => {
        if (!catOk(e.category)) return
        if (!matchAll(ws, [e.name, e.display_name_student, e.category, e.manufacturer, e.model_name, e.tag_id])) return
        rows.push({ type: 'eq', key: 'e' + e.id, name: e.name, category: e.category, eq: e })
      })
    } else {
      Object.entries(kitGroups).forEach(([name, members]) => {
        const cat = members[0].category
        if (!catOk(cat)) return
        const parts = members.flatMap(k => (k.items || []).map(i => i.equipment ? dispEq(i.equipment) : i.custom_name))
        if (!matchAll(ws, [name, cat, ...members.map(k => k.name), ...parts])) return
        rows.push({ type: 'kitgroup', key: 'kg' + name, name, category: cat, members })
      })
      Object.entries(eqGroups).forEach(([name, members]) => {
        const cat = members[0].category
        if (!catOk(cat)) return
        if (!matchAll(ws, [name, cat, ...members.flatMap(e => [e.name, e.manufacturer, e.model_name, e.tag_id])])) return
        rows.push({ type: 'eqgroup', key: 'eg' + name, name, category: cat, members })
      })
    }
    return rows.sort((a, b) => heCmp(a.category, b.category) || heCmp(a.name, b.name))
  }, [isAdmin, allKits, allEquipment, kitGroups, eqGroups, search, categoryFilter])

  // ---------- שורות "בהזמנה" ----------
  const orderRows = useMemo(() => {
    const rows = []
    if (isAdmin) {
      Object.entries(kitLines).forEach(([kid, lines]) => {
        const k = kitById[kid] || lines[0].kit
        rows.push({ type: 'kit', key: 'k' + kid, kid: +kid, name: k?.name || 'ערכה', category: k?.category || '', kit: k, lines })
      })
      directLines.forEach(l => {
        const e = eqById[l.equipment_id] || l.equipment
        rows.push({ type: 'line', key: 'l' + l.id, name: e?.name || 'פריט', category: e?.category || '', eq: e, line: l })
      })
    } else {
      const kg = {}
      Object.entries(kitLines).forEach(([kid, lines]) => {
        const k = kitById[kid] || lines[0].kit
        const name = dispKit(k)
        ;(kg[name] = kg[name] || { kits: [], lines: [], category: k?.category || '' })
        kg[name].kits.push(+kid); kg[name].lines.push(...lines)
      })
      Object.entries(kg).forEach(([name, g]) => rows.push({ type: 'kitgroup', key: 'kg' + name, name, category: g.category, ...g, members: kitGroups[name] || g.kits.map(x => kitById[x]).filter(Boolean) }))
      const eg = {}
      directLines.forEach(l => {
        const e = eqById[l.equipment_id] || l.equipment
        const name = dispEq(e)
        ;(eg[name] = eg[name] || { lines: [], category: e?.category || '' }).lines.push(l)
      })
      Object.entries(eg).forEach(([name, g]) => rows.push({ type: 'eqgroup', key: 'eg' + name, name, category: g.category, lines: g.lines, members: eqGroups[name] || [] }))
    }
    // בלשונית "בהזמנה" — הכל ביחד, לפי סדר ההוספה (בלי חלוקה לקטגוריות)
    const firstId = (r) => Math.min(...(r.lines || [r.line]).filter(Boolean).map(l => l.id))
    return rows
      .filter(r => matchAll(ws, [r.name, r.category]))
      .sort((a, b) => firstId(a) - firstId(b))
  }, [isAdmin, kitLines, directLines, kitById, eqById, kitGroups, eqGroups, search, categoryFilter])

  // ---------- רכיבי תצוגה ----------
  const td = 'px-3 py-2 align-middle'
  const Cat = (c) => <td className={`${td} text-slate-500 text-xs`}>{c}</td>
  const dim = 'opacity-40 grayscale'

  // תתי-שורות של ערכה (חלקים) — לקטלוג
  const KitPartsRows = (kit, colSpan, key) => (
    <tr key={key} className="bg-slate-50/60">
      <td colSpan={colSpan} className="px-10 py-2">
        <ul className="text-xs text-slate-600 space-y-0.5">
          {(kit?.items || []).map(i => (
            <li key={i.id} className="flex gap-2">
              <span className="text-slate-300">└</span>
              <span>{i.equipment ? (isAdmin ? i.equipment.name : dispEq(i.equipment)) : i.custom_name}</span>
              {i.quantity_needed > 1 && <span className="text-slate-400">×{i.quantity_needed}</span>}
            </li>
          ))}
          {!(kit?.items || []).length && <li className="text-slate-400">אין פריטים בערכה</li>}
        </ul>
      </td>
    </tr>
  )

  // שורת חלק בהזמנה (עם עמודות הוזמן/יצא/חזר)
  const LineRow = ({ l, label, indent, swapOptions }) => {
    const req = l.quantity || 0
    const ia = accentIssued(req, l.quantity_issued)
    const ra = accentReturned(l.quantity_issued, l.quantity_returned)
    const gap = ia === 'gap' || ra === 'gap'
    return (
      <tr key={l.id} className={`${indent ? 'bg-slate-50/60' : ''} ${gap ? 'bg-rose-50' : ''}`}>
        <td className={`${td} ${indent ? 'pr-10' : ''}`}>
          {indent && <span className="text-slate-300 ml-1">└</span>}
          {gap && <span className="text-rose-600 font-extrabold ml-1">⚠</span>}
          <span className={indent ? 'text-slate-700' : 'font-bold text-slate-800'}>{label}</span>
          {isAdmin && swapOptions && swapOptions.length > 0 && (
            <select className="mr-2 text-[11px] border border-slate-200 rounded px-1 py-0.5 bg-white" value=""
              onChange={e => e.target.value && swapItem(l.id, +e.target.value)} disabled={!editable || busy}>
              <option value="">⇄ החלף…</option>
              {swapOptions.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}
            </select>
          )}
        </td>
        {Cat(indent ? '' : (eqById[l.equipment_id]?.category || ''))}
        <td className={`${td} bg-sky-50/30`}>
          <QtyInput col="req" value={req} max={!isAdmin && l.from_kit_id ? req : undefined}
            onChange={v => l.from_kit_id ? setLineQty(l, v) : run(() => setEqQty(l.equipment_id, v))}
            disabled={!editable || busy} />
        </td>
        <td className={`${td} bg-orange-50/30`}>
          <QtyInput col="iss" value={l.quantity_issued ?? null} allowEmpty accent={ia}
            onChange={v => setIssued(l.id, v)} disabled={!isAdmin || !editable || !canIssue || busy} />
        </td>
        <td className={`${td} bg-emerald-50/30`}>
          <QtyInput col="ret" value={l.quantity_returned ?? null} allowEmpty accent={ra}
            onChange={v => setReturned(l.id, v)} disabled={!isAdmin || !editable || !canReturn || busy} />
        </td>
      </tr>
    )
  }

  // חלקים מסוכמים לפי שם תצוגה (לסטודנט — כמה ערכות מאותה קבוצה)
  const AggParts = (lines) => {
    const m = {}
    lines.forEach(l => {
      const name = dispEq(eqById[l.equipment_id] || l.equipment)
      const a = (m[name] = m[name] || { req: 0, iss: [], ret: [] })
      a.req += l.quantity || 0; a.iss.push(l); a.ret.push(l)
    })
    return Object.entries(m).sort((a, b) => heCmp(a[0], b[0])).map(([name, a]) => {
      const iss = sumOrNull(a.iss, x => x.quantity_issued)
      const ret = sumOrNull(a.ret, x => x.quantity_returned)
      return (
        <tr key={name} className="bg-slate-50/60">
          <td className={`${td} pr-10 text-slate-700`}><span className="text-slate-300 ml-1">└</span>{name}</td>
          <td className={td}></td>
          <td className={`${td} text-center text-sky-700 font-bold`}>{a.req}</td>
          <td className={`${td} text-center text-orange-700 font-bold`}>{iss ?? '—'}</td>
          <td className={`${td} text-center text-emerald-700 font-bold`}>{ret ?? '—'}</td>
        </tr>
      )
    })
  }

  // ---------- רינדור ----------
  const TABS = [
    { key: 'catalog', label: '📋 רשימת ציוד להזמנה' },
    { key: 'order', label: `🛒 בהזמנה${order.items.length ? ` (${orderRowsCount(order)})` : ''}` },
  ]

  return (
    <div className="bg-white rounded-2xl border border-slate-100 overflow-hidden">
      <div className="px-5 py-3 bg-slate-50 border-b border-slate-100">
        <h2 className="font-bold text-slate-800">פריטים בהזמנה</h2>
        <p className="text-xs text-slate-500 mt-1">
          הקלד מספר בעמודת הכמות כדי להוסיף או לעדכן, 0 מסיר. Enter / חץ למטה עוברים לשורה הבאה באותה עמודה.
          {isAdmin && ' ברשימת הציוד אפשר להקליד ישר בעמודת "יצא" — הפריט ייכנס עם הוזמן 0.'}
          {isAdmin && ' ערכה = אוסף פריטים: בוחרים מהרשימה איזו ערכה יוצאת, ומסמנים יצא/חזר לכל פריט בנפרד (חסר = מורידים את המספר).'}
        </p>
      </div>

      <div className="px-5 pt-3 flex gap-2">
        {TABS.map(t => (
          <button key={t.key} onClick={() => setTab(t.key)}
            className={`flex-1 py-2 px-3 rounded-xl text-xs sm:text-sm font-bold transition-all
              ${tab === t.key ? 'bg-primary-600 text-white shadow-sm' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'}`}>
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'catalog' && !hasDates && !isAdmin && (
        <div className="mx-5 my-4 bg-amber-50 border-2 border-amber-300 rounded-xl p-4 text-center">
          <p className="font-bold text-amber-900 mb-1">⚠️ יש לקבוע קודם תאריכי מ- ועד-</p>
          <p className="text-xs text-amber-700">חובה למלא את התאריכים למעלה לפני שאפשר לבחור ציוד.</p>
        </div>
      )}

      <div className="px-5 py-3 space-y-3">
        <input type="text" value={search} onChange={e => setSearch(e.target.value)}
          placeholder="חיפוש — אפשר כמה מילים בכל סדר (למשל: canon c80)"
          className="w-full border border-slate-200 rounded-xl px-3 py-2 text-sm" />
        {tab === 'catalog' && allCategories.length > 0 && (
          <div className="flex gap-1.5 flex-wrap">
            <button onClick={() => setCategoryFilter('')}
              className={`text-xs px-3 py-1.5 rounded-lg font-medium ${!categoryFilter ? 'bg-primary-600 text-white' : 'bg-slate-50 text-slate-600 hover:bg-slate-100'}`}>
              כל הקטגוריות
            </button>
            {allCategories.map(c => (
              <button key={c} onClick={() => setCategoryFilter(c)}
                className={`text-xs px-3 py-1.5 rounded-lg font-medium ${categoryFilter === c ? 'bg-primary-600 text-white' : 'bg-slate-50 text-slate-600 hover:bg-slate-100'}`}>
                {c}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-xs text-slate-500">
            {tab === 'catalog' ? (
              <tr>
                <th className="text-right px-3 py-2 font-semibold">פריט</th>
                <th className="text-right px-3 py-2 font-semibold">קטגוריה</th>
                <th className="text-right px-3 py-2 font-semibold">זמין</th>
                <th className="text-right px-3 py-2 font-semibold bg-sky-50 text-sky-700">{isAdmin ? 'הוזמן' : 'כמות מוזמנת'}</th>
                {isAdmin && <th className="text-right px-3 py-2 font-semibold bg-orange-50 text-orange-700">יצא</th>}
                {isAdmin && <th className="text-right px-3 py-2 font-semibold bg-emerald-50 text-emerald-700">חזר</th>}
              </tr>
            ) : (
              <tr>
                <th className="text-right px-3 py-2 font-semibold">פריט</th>
                <th className="text-right px-3 py-2 font-semibold">קטגוריה</th>
                <th className="text-right px-3 py-2 font-semibold bg-sky-50 text-sky-700">הוזמן</th>
                <th className="text-right px-3 py-2 font-semibold bg-orange-50 text-orange-700">יצא</th>
                <th className="text-right px-3 py-2 font-semibold bg-emerald-50 text-emerald-700">חזר</th>
              </tr>
            )}
          </thead>
          <tbody className="divide-y divide-slate-50">
            {/* ================= רשימת ציוד להזמנה ================= */}
            {tab === 'catalog' && (hasDates || isAdmin) && catalogRows.map(r => {
              const isOpen = isOpenKey(r.key)
              const cols = isAdmin ? 6 : 4

              if (r.type === 'kit') { // מחסן — ערכה ספציפית
                const k = r.kit
                const lines = kitLines[k.id]
                const inOrder = !!lines
                const av = kitAv(k.id)
                const out = inOrder && lines.every(l => (l.quantity_issued || 0) > 0)
                const back = inOrder && out && lines.every(l => (l.quantity_returned || 0) >= (l.quantity_issued || 0))
                const blocked = !inOrder && av === 0
                return (
                  <React.Fragment key={r.key}>
                    <tr className={`${inOrder ? 'bg-primary-50/30' : ''} ${blocked ? dim : ''}`}>
                      <td className={`${td} font-bold`}>
                        <Arrow open={isOpen} onClick={() => toggle(r.key)} /><KitTag n={(k.items || []).length} />{k.name}
                        {k.display_name_student && <span className="block text-[10px] font-normal text-slate-400 mr-7">לסטודנט: {k.display_name_student}</span>}
                      </td>
                      {Cat(k.category)}
                      <td className={`${td} text-xs font-bold ${av ? 'text-emerald-700' : 'text-rose-700'}`}>{av ? 'זמינה' : (inOrder ? 'בהזמנה' : 'לא זמינה בתאריכים')}</td>
                      <td className={td}><QtyInput col="req" value={inOrder && lines.some(l => l.quantity > 0) ? 1 : 0} max={inOrder || av ? 1 : 0} onChange={v => setKitInOrder(k.id, v > 0)} disabled={!editable || busy || blocked} /></td>
                      <td className={td}><QtyInput col="iss" value={out ? 1 : (inOrder ? 0 : null)} allowEmpty max={1} accent={out ? 'match' : 'empty'} onChange={v => setKitIssued(k.id, !!v)} disabled={!editable || !canIssue || busy || blocked} /></td>
                      <td className={td}><QtyInput col="ret" value={back ? 1 : (out ? 0 : null)} allowEmpty max={1} accent={back ? 'match' : 'empty'} onChange={v => setKitReturned(k.id, !!v)} disabled={!editable || !canReturn || !out || busy} /></td>
                    </tr>
                    {isOpen && KitPartsRows(k, cols, r.key + '-parts')}
                  </React.Fragment>
                )
              }

              if (r.type === 'eq') { // מחסן — פריט ספציפי
                const e = r.eq
                const lines = directByEq[e.id] || []
                const l = lines[0]
                const inv = eqInv(e.id)
                const av = eqAv(e)
                const limited = eqLimited(e)
                const maxQ = limited ? eqFree(e) + ownQty(e.id) : undefined
                const blocked = limited && !l && maxQ === 0
                return (
                  <tr key={r.key} className={`${l ? 'bg-primary-50/30' : ''} ${blocked ? dim : ''}`}>
                    <td className={`${td} font-bold`}>
                      {e.is_key_product && <span title="מוצר מפתח" className="ml-1">🔑</span>}{e.name}
                      {e.manufacturer && <span className="text-xs text-slate-400 mr-2 font-normal">({e.manufacturer})</span>}
                    </td>
                    {Cat(e.category)}
                    <td className={`${td} text-xs`}>
                      <span className="text-slate-500">סה״כ </span><span className="font-bold">{e.quantity}</span>
                      {(inv.reserved ?? 0) > 0 && <span className="text-sky-700 mr-2">·{inv.reserved} שמור</span>}
                      {(inv.checked_out ?? 0) > 0 && <span className="text-orange-700 mr-2">·{inv.checked_out} בחוץ</span>}
                      {limited
                        ? <div className={`font-bold ${av ? 'text-emerald-700' : 'text-rose-700'}`}>🔑 זמין: {av}</div>
                        : <div className="text-[10px] text-slate-400">ללא הגבלת מלאי</div>}
                      {(inv.in_kits ?? 0) > 0 && <div className="text-[10px] text-slate-500">{inv.in_kits} בערכות</div>}
                    </td>
                    <td className={td}><QtyInput col="req" value={ownQty(e.id)} max={maxQ} onChange={v => run(() => setEqQty(e.id, v))} disabled={!editable || busy || blocked} /></td>
                    <td className={td}><QtyInput col="iss" value={l ? (l.quantity_issued ?? null) : null} allowEmpty max={maxQ} accent={l ? accentIssued(l.quantity || 0, l.quantity_issued) : 'empty'} onChange={v => setEqIssuedFromCatalog(e.id, v)} disabled={!editable || !canIssue || busy || blocked} /></td>
                    <td className={td}><QtyInput col="ret" value={l ? (l.quantity_returned ?? null) : null} allowEmpty accent={l ? accentReturned(l.quantity_issued, l.quantity_returned) : 'empty'} onChange={v => l && setReturned(l.id, v)} disabled={!l || !editable || !canReturn || busy} /></td>
                  </tr>
                )
              }

              if (r.type === 'kitgroup') { // סטודנט — קבוצת ערכות
                const inOrder = r.members.filter(k => kitLines[k.id]).length
                const free = r.members.filter(k => !kitLines[k.id] && kitAv(k.id) > 0).length
                const max = inOrder + free
                const blocked = max === 0
                const sample = r.members.find(k => kitLines[k.id]) || r.members[0]
                return (
                  <React.Fragment key={r.key}>
                    <tr className={`${inOrder ? 'bg-primary-50/30' : ''} ${blocked ? dim : ''}`}>
                      <td className={`${td} font-bold`}><Arrow open={isOpen} onClick={() => toggle(r.key)} /><KitTag n={(sample?.items || []).length} />{r.name}</td>
                      {Cat(r.category)}
                      <td className={`${td} text-xs font-bold ${free ? 'text-emerald-700' : 'text-rose-700'}`}>{free ? `זמין: ${free}` : 'לא זמין בתאריכים'}</td>
                      <td className={td}><QtyInput col="req" value={inOrder} max={max} onChange={v => setKitGroupQty(r.members, v)} disabled={!editable || busy || blocked} /></td>
                    </tr>
                    {isOpen && KitPartsRows(sample, cols, r.key + '-parts')}
                  </React.Fragment>
                )
              }

              // eqgroup — סטודנט: קבוצת פריטים
              const have = r.members.reduce((s, e) => s + ownQty(e.id), 0)
              const limited = r.members.some(eqLimited)
              const free = r.members.reduce((s, e) => s + eqFree(e), 0)
              const max = limited ? have + free : undefined
              const blocked = limited && max === 0
              const isKey = r.members.some(e => e.is_key_product)
              return (
                <tr key={r.key} className={`${have ? 'bg-primary-50/30' : ''} ${blocked ? dim : ''}`}>
                  <td className={`${td} font-bold`}>{isKey && <span title="מוצר מפתח" className="ml-1">🔑</span>}{r.name}</td>
                  {Cat(r.category)}
                  <td className={`${td} text-xs font-bold ${blocked ? 'text-rose-700' : 'text-emerald-700'}`}>
                    {blocked ? 'לא זמין בתאריכים' : (limited ? `זמין: ${free}` : 'זמין')}
                  </td>
                  <td className={td}><QtyInput col="req" value={have} max={max} onChange={v => setEqGroupQty(r.members, v)} disabled={!editable || busy || blocked} /></td>
                </tr>
              )
            })}

            {/* ================= בהזמנה ================= */}
            {tab === 'order' && orderRows.map(r => {
              const isOpen = isOpenKey(r.key)

              if (r.type === 'kit') { // מחסן — ערכה ספציפית בהזמנה = אוסף פריטים חי
                const lines = r.lines
                const partsReq = lines.filter(l => (l.quantity || 0) > 0 || (l.quantity_issued || 0) > 0)
                const nIss = lines.filter(l => (l.quantity_issued || 0) > 0).length
                const nRet = lines.filter(l => (l.quantity_issued || 0) > 0 && (l.quantity_returned || 0) >= (l.quantity_issued || 0)).length
                const set = (v) => v !== null && v !== undefined
                const allOut = lines.length > 0 && lines.every(l => set(l.quantity_issued))
                const allBack = nIss > 0 && lines.filter(l => (l.quantity_issued || 0) > 0).every(l => set(l.quantity_returned))
                const someGap = lines.some(l => accentIssued(l.quantity || 0, l.quantity_issued) === 'gap' || accentReturned(l.quantity_issued, l.quantity_returned) === 'gap')
                const groupName = dispKit(r.kit)
                const group = kitGroups[groupName] || []
                const freeOf = (k) => k.id !== r.kid && !kitLines[k.id] && kitAv(k.id) > 0
                const sameOpts = group.filter(freeOf)
                const otherOpts = allKits.filter(k => k.category === r.category && dispKit(k) !== groupName && freeOf(k))
                const inOrderOfGroup = Object.keys(kitLines).filter(kid => dispKit(kitById[kid] || {}) === groupName).length
                const btn = 'text-[11px] font-bold px-2 py-1 rounded-lg disabled:opacity-40'
                return (
                  <React.Fragment key={r.key}>
                    <tr className={someGap ? 'bg-rose-50' : 'bg-violet-50/50'}>
                      <td className={`${td} font-bold`} colSpan={2}>
                        <div className="flex items-center flex-wrap gap-y-1">
                          <Arrow open={isOpen} onClick={() => toggle(r.key)} />
                          {someGap && <span className="text-rose-600 font-extrabold ml-1">⚠</span>}
                          <KitTag n={lines.length} />
                          {/* בחירת איזו ערכה בפועל יוצאת */}
                          {editable && (sameOpts.length > 0 || otherOpts.length > 0) ? (
                            <select className="text-sm font-bold border border-violet-300 rounded-lg px-2 py-1 bg-white max-w-[22rem]"
                              value={r.kid} disabled={busy}
                              title="בחר איזו ערכה בפועל יוצאת"
                              onChange={e => +e.target.value !== r.kid && swapKit(r.kid, +e.target.value)}>
                              <option value={r.kid}>{r.name}</option>
                              {sameOpts.length > 0 && <optgroup label={`אותו סוג — ${groupName}`}>
                                {sameOpts.map(k => <option key={k.id} value={k.id}>{k.name}</option>)}
                              </optgroup>}
                              {otherOpts.length > 0 && <optgroup label={`ערכות אחרות ב${r.category}`}>
                                {otherOpts.map(k => <option key={k.id} value={k.id}>{k.name}</option>)}
                              </optgroup>}
                            </select>
                          ) : <span>{r.name}</span>}
                          {editable && sameOpts.length > 0 && (
                            <button type="button" disabled={busy} onClick={() => setKitInOrder(sameOpts[0].id, true)}
                              className={`${btn} mr-2 bg-white border border-violet-200 text-violet-700 hover:bg-violet-50`}
                              title={`יש עוד ${sameOpts.length} פנויות מסוג זה`}>
                              + עוד ערכה מסוג זה ({inOrderOfGroup} בהזמנה)
                            </button>
                          )}
                          {editable && (
                            <button type="button" disabled={busy}
                              onClick={() => confirm(`להסיר את הערכה '${r.name}' מההזמנה?`) && run(() => ordersAPI.removeKit(id, r.kid))}
                              className={`${btn} mr-1 text-rose-600 hover:bg-rose-50`}>✕ הסר ערכה</button>
                          )}
                        </div>
                        <div className="text-[11px] font-normal text-slate-500 mt-1 mr-7">
                          {partsReq.length} פריטים בערכה · יצאו {nIss}/{lines.length}{canReturn || nRet ? ` · חזרו ${nRet}/${nIss}` : ''}
                          {r.kit?.display_name_student && <span className="text-slate-400"> · לסטודנט: {r.kit.display_name_student}</span>}
                        </div>
                      </td>
                      <td className={`${td} bg-sky-50/30 text-center text-[11px] text-slate-400`}>לפי פריט ↓</td>
                      <td className={`${td} bg-orange-50/30 text-center`}>
                        {allOut
                          ? <span className={`text-[11px] font-bold ${nIss < lines.length ? 'text-rose-700' : 'text-emerald-700'}`}>{nIss < lines.length ? `⚠ יצאה חסרה` : '✓ יצאה'}</span>
                          : <button type="button" disabled={!editable || !canIssue || busy} onClick={() => setKitIssued(r.kid, true)}
                              className={`${btn} bg-orange-100 text-orange-800 hover:bg-orange-200`}>✓ הכל יצא</button>}
                      </td>
                      <td className={`${td} bg-emerald-50/30 text-center`}>
                        {allBack
                          ? <span className={`text-[11px] font-bold ${nRet < nIss ? 'text-rose-700' : 'text-emerald-700'}`}>{nRet < nIss ? '⚠ חזרה חסרה' : '✓ חזרה'}</span>
                          : <button type="button" disabled={!editable || !canReturn || !nIss || busy} onClick={() => setKitReturned(r.kid, true)}
                              className={`${btn} bg-emerald-100 text-emerald-800 hover:bg-emerald-200`}>✓ הכל חזר</button>}
                      </td>
                    </tr>
                    {isOpen && [...lines].sort((a, b) => heCmp(eqById[a.equipment_id]?.name, eqById[b.equipment_id]?.name)).map(l => (
                      LineRow({ l, indent: true, label: eqById[l.equipment_id]?.name || l.equipment?.name || 'פריט' })
                    ))}
                  </React.Fragment>
                )
              }

              if (r.type === 'line') { // מחסן — פריט בודד
                const group = eqGroups[dispEq(r.eq)] || []
                const swapOpts = group.filter(e => e.id !== r.line.equipment_id)
                return LineRow({ l: r.line, label: r.name + (r.eq?.display_name_student ? ` (לסטודנט: ${r.eq.display_name_student})` : ''), swapOptions: swapOpts })
              }

              if (r.type === 'kitgroup') { // סטודנט — קבוצת ערכות בהזמנה
                const n = r.kits.length
                const free = r.members.filter(k => !kitLines[k.id] && kitAv(k.id) > 0).length
                const iss = sumOrNull(r.lines, l => l.quantity_issued)
                const ret = sumOrNull(r.lines, l => l.quantity_returned)
                return (
                  <React.Fragment key={r.key}>
                    <tr className="bg-violet-50/40">
                      <td className={`${td} font-bold`}>
                        <Arrow open={isOpen} onClick={() => toggle(r.key)} /><KitTag />{r.name}
                        <div className="text-[11px] font-normal text-slate-500 mt-0.5 mr-7">{n > 1 ? `${n} ערכות · ` : ''}הפריטים בערכה מפורטים למטה</div>
                      </td>
                      {Cat(r.category)}
                      <td className={`${td} bg-sky-50/30`}><QtyInput col="req" value={n} max={n + free} onChange={v => setKitGroupQty(r.members, v)} disabled={!editable || busy} /></td>
                      <td className={`${td} bg-orange-50/30 text-center text-[11px] text-slate-500`}>{iss === null ? '—' : `יצאו ${r.lines.filter(l => l.quantity_issued > 0).length}/${r.lines.length}`}</td>
                      <td className={`${td} bg-emerald-50/30 text-center text-[11px] text-slate-500`}>{ret === null ? '—' : `חזרו ${r.lines.filter(l => l.quantity_returned > 0).length}/${r.lines.filter(l => l.quantity_issued > 0).length}`}</td>
                    </tr>
                    {isOpen && AggParts(r.lines)}
                  </React.Fragment>
                )
              }

              // eqgroup — סטודנט: קבוצת פריטים בהזמנה
              const have = r.lines.reduce((s, l) => s + (l.quantity || 0), 0)
              const limited = r.members.some(eqLimited)
              const free = r.members.reduce((s, e) => s + eqFree(e), 0)
              const iss = sumOrNull(r.lines, l => l.quantity_issued)
              const ret = sumOrNull(r.lines, l => l.quantity_returned)
              return (
                <tr key={r.key}>
                  <td className={`${td} font-bold`}>{r.name}</td>
                  {Cat(r.category)}
                  <td className={`${td} bg-sky-50/30`}><QtyInput col="req" value={have} max={limited ? have + free : undefined} onChange={v => setEqGroupQty(r.members, v)} disabled={!editable || busy} /></td>
                  <td className={`${td} bg-orange-50/30`}><QtyInput col="iss" value={iss} allowEmpty accent={accentIssued(have, iss)} disabled /></td>
                  <td className={`${td} bg-emerald-50/30`}><QtyInput col="ret" value={ret} allowEmpty accent={accentReturned(iss, ret)} disabled /></td>
                </tr>
              )
            })}
            {tab === 'order' && order.items.length === 0 && (
              <tr><td colSpan={5} className="px-4 py-8 text-center text-slate-400">אין פריטים בהזמנה — עבור ל"רשימת ציוד להזמנה" כדי להוסיף</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// מספר שורות להצגה בלשונית (ערכה = 1)
function orderRowsCount(order) {
  const kits = new Set(order.items.filter(i => i.from_kit_id || i.kit_id).map(i => i.from_kit_id || i.kit_id))
  return kits.size + order.items.filter(i => i.equipment_id && !i.from_kit_id).length
}
