import React, { useState, useEffect, useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { ordersAPI, ORDER_STATUS_META } from '../../api'
import { yearName } from '../../lib/years'
import OrderSummary from '../../components/OrderSummary'
import { format, isToday, isTomorrow } from 'date-fns'

/*
 * לוח בקרה למחסן — רק מה שצריך לטפל בו: הזמנות.
 * (נתוני ציוד/ערכות נמצאים בעמוד "ציוד וערכות")
 */

const fmt = (d) => d ? format(new Date(d), 'dd/MM HH:mm') : '—'
const dayLabel = (d) => !d ? '' : isToday(new Date(d)) ? 'היום' : isTomorrow(new Date(d)) ? 'מחר' : format(new Date(d), 'dd/MM')

function Card({ label, value, hint, tone, onClick }) {
  const tones = {
    sky: 'border-sky-200 bg-sky-50 text-sky-800',
    blue: 'border-blue-200 bg-blue-50 text-blue-800',
    orange: 'border-orange-200 bg-orange-50 text-orange-800',
    rose: 'border-rose-300 bg-rose-50 text-rose-800',
    emerald: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  }
  const zero = !value
  return (
    <button onClick={onClick}
      className={`rounded-2xl border-2 p-4 text-right w-full transition-all hover:shadow-md
        ${zero ? 'border-slate-100 bg-white text-slate-400' : tones[tone]}`}>
      <p className="text-4xl font-extrabold leading-none">{value}</p>
      <p className="text-sm font-bold mt-2">{label}</p>
      {hint && <p className="text-[11px] opacity-75 mt-0.5">{hint}</p>}
    </button>
  )
}

function OrderRow({ o, note, noteTone = 'slate', onOpen }) {
  const meta = ORDER_STATUS_META[o.status] || { label: o.status, color: 'bg-slate-100' }
  const tones = { rose: 'text-rose-700 bg-rose-50', amber: 'text-amber-800 bg-amber-50', slate: 'text-slate-600 bg-slate-50', blue: 'text-blue-700 bg-blue-50' }
  return (
    <button onClick={onOpen} className="w-full text-right px-4 py-3 hover:bg-slate-50 transition-colors flex items-start gap-3">
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-bold text-slate-800">#{o.id} · {o.student?.name}</span>
          {o.student?.year && <span className="text-xs text-slate-400">{yearName(null, o.student.year)}</span>}
          <span className={`text-[11px] font-bold px-2 py-0.5 rounded ${meta.color}`}>{meta.label}</span>
          {note && <span className={`text-[11px] font-bold px-2 py-0.5 rounded ${tones[noteTone]}`}>{note}</span>}
        </div>
        {o.production_name && <p className="text-xs text-slate-500 mt-0.5">🎬 {o.production_name}</p>}
        <p className="text-xs text-slate-500 mt-0.5">איסוף: {fmt(o.loan_date)} · החזרה: {fmt(o.due_date)}</p>
        <OrderSummary order={o} max={4} />
      </div>
      <span className="text-primary-600 text-sm font-bold self-center whitespace-nowrap">פתח ‹</span>
    </button>
  )
}

function Section({ title, count, empty, children, tone = 'slate' }) {
  const head = { rose: 'text-rose-700', slate: 'text-slate-800', sky: 'text-sky-800', blue: 'text-blue-800', orange: 'text-orange-800' }
  return (
    <div className="bg-white rounded-2xl border border-slate-100 shadow-sm overflow-hidden">
      <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
        <h2 className={`font-extrabold ${head[tone]}`}>{title}</h2>
        <span className="text-xs font-bold bg-slate-100 text-slate-600 px-2 py-0.5 rounded-lg">{count}</span>
      </div>
      {count === 0
        ? <p className="px-4 py-6 text-center text-sm text-slate-400">{empty}</p>
        : <div className="divide-y divide-slate-50">{children}</div>}
    </div>
  )
}

export default function ManagerDashboard() {
  const navigate = useNavigate()
  const [orders, setOrders] = useState([])
  const [loading, setLoading] = useState(true)
  const [updated, setUpdated] = useState(null)

  const load = async () => {
    try {
      const r = await ordersAPI.getAll({ status: 'pending,ready,checked_out,returned' })
      setOrders(r.data || [])
      setUpdated(new Date())
    } catch (e) { console.error(e) }
    finally { setLoading(false) }
  }
  useEffect(() => {
    load()
    const t = setInterval(load, 30000)
    window.addEventListener('focus', load)
    return () => { clearInterval(t); window.removeEventListener('focus', load) }
  }, [])

  const g = useMemo(() => {
    const now = new Date()
    const by = (st) => orders.filter(o => o.status === st)
    const soonest = (a, b) => new Date(a.loan_date || a.requested_at) - new Date(b.loan_date || b.requested_at)
    const out = by('checked_out')
    const overdue = out.filter(o => o.due_date && new Date(o.due_date) < now)
      .sort((a, b) => new Date(a.due_date) - new Date(b.due_date))
    return {
      pending: by('pending').sort(soonest),
      ready: by('ready').sort(soonest),
      out,
      overdue,
      returned: by('returned'),
      pickupsToday: orders.filter(o => ['pending', 'ready'].includes(o.status) && o.loan_date && isToday(new Date(o.loan_date))),
      returnsToday: out.filter(o => o.due_date && isToday(new Date(o.due_date))),
    }
  }, [orders])

  const open = (o) => navigate(`/manager/orders/${o.id}`)
  const goTab = (t) => navigate(`/manager/orders?tab=${encodeURIComponent(t)}`)

  if (loading) return <div className="flex items-center justify-center h-64"><div className="spinner" /></div>

  return (
    <div className="space-y-5" dir="rtl">
      <div className="flex items-end justify-between flex-wrap gap-2">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-800">לוח בקרה</h1>
          <p className="text-slate-500 text-sm mt-1">מה מחכה לטיפול במחסן</p>
        </div>
        {updated && <span className="text-[11px] text-slate-400">עודכן {format(updated, 'HH:mm')} · מתעדכן לבד</span>}
      </div>

      {/* המספרים החשובים */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Card label="ממתינות לטיפול" hint="הזמנות חדשות שצריך להכין" value={g.pending.length} tone="sky" onClick={() => goTab('pending')} />
        <Card label="מוכנות לאיסוף" hint="מחכות שהסטודנט יגיע" value={g.ready.length} tone="blue" onClick={() => goTab('ready,checked_out')} />
        <Card label="ציוד בחוץ" hint="הזמנות פתוחות אצל סטודנטים" value={g.out.length} tone="orange" onClick={() => goTab('ready,checked_out')} />
        <Card label="באיחור" hint="לא הוחזרו בזמן" value={g.overdue.length} tone="rose" onClick={() => goTab('ready,checked_out')} />
      </div>

      {/* היום */}
      <div className="grid grid-cols-2 gap-3">
        <div className="bg-white rounded-xl border border-slate-100 px-4 py-3 flex items-center justify-between">
          <span className="text-sm font-bold text-slate-700">איסופים היום</span>
          <span className="text-2xl font-extrabold text-blue-700">{g.pickupsToday.length}</span>
        </div>
        <div className="bg-white rounded-xl border border-slate-100 px-4 py-3 flex items-center justify-between">
          <span className="text-sm font-bold text-slate-700">החזרות היום</span>
          <span className="text-2xl font-extrabold text-emerald-700">{g.returnsToday.length}</span>
        </div>
      </div>

      {g.overdue.length > 0 && (
        <Section title="⚠️ באיחור — לא הוחזרו" count={g.overdue.length} tone="rose">
          {g.overdue.map(o => <OrderRow key={o.id} o={o} onOpen={() => open(o)}
            note={`איחור ${Math.max(1, Math.ceil((new Date() - new Date(o.due_date)) / 86400000))} ימים`} noteTone="rose" />)}
        </Section>
      )}

      <Section title="ממתינות לטיפול" count={g.pending.length} tone="sky" empty="אין הזמנות חדשות ✓">
        {g.pending.map(o => <OrderRow key={o.id} o={o} onOpen={() => open(o)}
          note={o.loan_date ? `איסוף ${dayLabel(o.loan_date)}` : 'בלי תאריך'}
          noteTone={o.loan_date && (isToday(new Date(o.loan_date)) || new Date(o.loan_date) < new Date()) ? 'amber' : 'slate'} />)}
      </Section>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Section title="מוכנות לאיסוף" count={g.ready.length} tone="blue" empty="אין הזמנות שמחכות לאיסוף">
          {g.ready.map(o => <OrderRow key={o.id} o={o} onOpen={() => open(o)} note={o.loan_date ? `איסוף ${dayLabel(o.loan_date)}` : ''} noteTone="blue" />)}
        </Section>
        <Section title="חוזרות היום" count={g.returnsToday.length} tone="orange" empty="אין החזרות מתוכננות להיום">
          {g.returnsToday.map(o => <OrderRow key={o.id} o={o} onOpen={() => open(o)} />)}
        </Section>
      </div>

      {g.returned.length > 0 && (
        <Section title="חזרו — לבדיקה וסגירה" count={g.returned.length}>
          {g.returned.map(o => <OrderRow key={o.id} o={o} onOpen={() => open(o)} />)}
        </Section>
      )}
    </div>
  )
}
