import React, { useEffect, useState } from 'react'
import { settingsAPI, studyYearsAPI } from '../../api'
import { loadYears } from '../../lib/years'

export default function SettingsPage() {
  const [years, setYears] = useState([])
  const [newName, setNewName] = useState('')
  const [termsUrl, setTermsUrl] = useState('')
  const [savedMsg, setSavedMsg] = useState('')

  const refresh = async () => {
    const r = await studyYearsAPI.getAll()
    setYears(r.data)
    loadYears(true)
  }
  useEffect(() => {
    refresh()
    settingsAPI.get().then(r => setTermsUrl(r.data.terms_url || '')).catch(() => {})
  }, [])

  const err = (e) => alert(e.response?.data?.detail || 'שגיאה')

  const add = async () => {
    if (!newName.trim()) return
    try { await studyYearsAPI.create({ name: newName.trim() }); setNewName(''); refresh() } catch (e) { err(e) }
  }
  const rename = async (y, name) => {
    if (!name.trim() || name.trim() === y.name) return
    try { await studyYearsAPI.update(y.id, { name: name.trim() }); refresh() } catch (e) { err(e) }
  }
  const toggle = async (y) => {
    try { await studyYearsAPI.update(y.id, { active: !y.active }); refresh() } catch (e) { err(e) }
  }
  const move = async (idx, dir) => {
    const a = years[idx], b = years[idx + dir]
    if (!a || !b) return
    try {
      await studyYearsAPI.update(a.id, { sort_order: b.sort_order ?? idx + dir })
      await studyYearsAPI.update(b.id, { sort_order: a.sort_order ?? idx })
      refresh()
    } catch (e) { err(e) }
  }
  const saveTerms = async () => {
    try {
      const r = await settingsAPI.update({ terms_url: termsUrl })
      setTermsUrl(r.data.terms_url || '')
      setSavedMsg('נשמר ✓'); setTimeout(() => setSavedMsg(''), 2500)
    } catch (e) { err(e) }
  }

  return (
    <div className="space-y-6 max-w-3xl" dir="rtl">
      <h1 className="text-2xl font-extrabold text-slate-800">הגדרות</h1>

      <div className="bg-white rounded-2xl border border-slate-100 p-5 space-y-4">
        <div>
          <h2 className="font-bold text-slate-800">שנות לימוד ומסלולים</h2>
          <p className="text-xs text-slate-500 mt-1">
            למשל: שנה א'–ד', שלוחה חרדית, תסריטאות, בוגרים. כל משתמש משויך לאחד מהם,
            ובכל פריט וערכה אפשר לבחור מי רשאי להזמין. מסלול שהושבת לא יופיע לבחירה, אבל משתמשים שכבר משויכים אליו נשארים.
          </p>
        </div>
        <div className="divide-y divide-slate-100 border border-slate-100 rounded-xl">
          {years.map((y, idx) => (
            <div key={y.id} className={`flex items-center gap-2 px-3 py-2 ${y.active ? '' : 'opacity-50'}`}>
              <div className="flex flex-col">
                <button onClick={() => move(idx, -1)} disabled={idx === 0} className="text-xs text-slate-400 hover:text-slate-700 disabled:opacity-30">▲</button>
                <button onClick={() => move(idx, 1)} disabled={idx === years.length - 1} className="text-xs text-slate-400 hover:text-slate-700 disabled:opacity-30">▼</button>
              </div>
              <input defaultValue={y.name} onBlur={e => rename(y, e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter') e.target.blur() }}
                className="flex-1 border border-slate-200 rounded-lg px-3 py-1.5 text-sm" />
              <button onClick={() => toggle(y)}
                className={`text-xs font-bold px-3 py-1.5 rounded-lg ${y.active ? 'bg-slate-100 text-slate-600 hover:bg-slate-200' : 'bg-green-50 text-green-700 hover:bg-green-100'}`}>
                {y.active ? 'השבת' : 'הפעל'}
              </button>
            </div>
          ))}
        </div>
        <div className="flex gap-2">
          <input value={newName} onChange={e => setNewName(e.target.value)} onKeyDown={e => e.key === 'Enter' && add()}
            placeholder="שם שנה / מסלול חדש (למשל: שלוחה חרדית)"
            className="flex-1 border border-slate-200 rounded-xl px-3 py-2 text-sm" />
          <button onClick={add} className="bg-primary-600 hover:bg-primary-700 text-white font-bold px-4 py-2 rounded-xl text-sm">+ הוסף</button>
        </div>
      </div>

      <div className="bg-white rounded-2xl border border-slate-100 p-5 space-y-3">
        <div>
          <h2 className="font-bold text-slate-800">תקנון המחסן</h2>
          <p className="text-xs text-slate-500 mt-1">
            קישור למסמך התקנון (למשל קובץ ב-Google Drive או דף באתר). הסטודנט חייב לסמן שקרא ומסכים לתקנון לפני שהוא חותם על קבלת הציוד.
          </p>
        </div>
        <div className="flex gap-2">
          <input value={termsUrl} onChange={e => setTermsUrl(e.target.value)} dir="ltr"
            placeholder="https://..."
            className="flex-1 border border-slate-200 rounded-xl px-3 py-2 text-sm" />
          <button onClick={saveTerms} className="bg-primary-600 hover:bg-primary-700 text-white font-bold px-4 py-2 rounded-xl text-sm">שמור</button>
        </div>
        {savedMsg && <p className="text-xs text-green-700 font-bold">{savedMsg}</p>}
        {termsUrl && <a href={termsUrl} target="_blank" rel="noreferrer" className="text-xs text-primary-600 underline">פתח את התקנון לבדיקה ↗</a>}
      </div>
    </div>
  )
}
