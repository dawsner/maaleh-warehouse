import React from 'react'

/*
 * תקציר תכולת הזמנה לרשימות: ערכה = צ'יפ אחד (סגול, "ערכה"), פריט בודד = צ'יפ אפור.
 * סטודנט רואה שם תצוגה (בלי קוד מחסן) וערכות מאותו סוג מקובצות ל"×2".
 */
export function summarize(order, student = false) {
  const rows = order.summary || []
  if (!student) return rows.map(r => ({ ...r, label: r.name }))
  const m = {}
  rows.forEach(r => {
    const key = r.type + ':' + r.student_name
    if (m[key]) m[key].qty += r.qty
    else m[key] = { ...r, label: r.student_name }
  })
  return Object.values(m)
}

export function summaryText(order, student = false) {
  const kits = (order.summary || []).filter(r => r.type === 'kit').length
  const items = (order.summary || []).filter(r => r.type === 'item').length
  const parts = []
  if (kits) parts.push(kits === 1 ? 'ערכה אחת' : `${kits} ערכות`)
  if (items) parts.push(items === 1 ? 'פריט אחד' : `${items} פריטים`)
  return parts.join(' + ') || 'ריקה'
}

export default function OrderSummary({ order, student = false, max = 5 }) {
  const rows = summarize(order, student)
  if (!rows.length) return null
  return (
    <div className="flex flex-wrap gap-1.5 mt-2">
      {rows.slice(0, max).map(r => (
        <span key={r.type + r.id} className={`text-xs px-2 py-0.5 rounded-lg
          ${r.type === 'kit' ? 'bg-violet-50 text-violet-800 border border-violet-200' : 'bg-slate-100 text-slate-600'}`}>
          {r.type === 'kit' && <span className="font-bold text-violet-600">ערכה · </span>}
          {r.label}
          {r.qty > 1 && <span className="font-bold"> ×{r.qty}</span>}
        </span>
      ))}
      {rows.length > max && <span className="text-xs text-slate-400 px-1 py-0.5">+{rows.length - max} נוספים</span>}
    </div>
  )
}
