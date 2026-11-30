import { useEffect, useState } from 'react'
import { studyYearsAPI } from '../api'

// שנות לימוד / מסלולים — נטענות פעם אחת ונשמרות בזיכרון. המחסן מנהל אותן בעמוד "הגדרות".
const FALLBACK = [
  { id: 1, name: "שנה א'", active: true }, { id: 2, name: "שנה ב'", active: true },
  { id: 3, name: "שנה ג'", active: true }, { id: 4, name: "שנה ד'", active: true },
]
let cache = null
let pending = null
const listeners = new Set()

export function loadYears(force = false) {
  if (cache && !force) return Promise.resolve(cache)
  if (pending && !force) return pending
  pending = studyYearsAPI.getAll()
    .then(r => { cache = r.data?.length ? r.data : FALLBACK; listeners.forEach(fn => fn(cache)); return cache })
    .catch(() => { cache = cache || FALLBACK; return cache })
    .finally(() => { pending = null })
  return pending
}

export function useStudyYears() {
  const [years, setYears] = useState(cache || FALLBACK)
  useEffect(() => {
    listeners.add(setYears)
    loadYears().then(setYears)
    return () => listeners.delete(setYears)
  }, [])
  return years
}

export function yearName(years, id) {
  if (id === null || id === undefined || id === '') return ''
  const y = (years || cache || FALLBACK).find(x => x.id === Number(id))
  return y ? y.name : `שנה ${id}`
}

// "1,3,7" → [1,3,7]
export const parseYears = (s) => String(s || '').split(',').map(x => parseInt(x)).filter(n => !isNaN(n))
