'use client'

import { CalendarDays, RotateCw, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { apiFetch, apiErrorMessage } from '@/lib/api'

type Slot = { date: string; start: string; end: string }
type Visit = Slot & {
  reference: string; version: number; service: string; area: string
  status: 'confirmed' | 'past' | 'cancelled'
  events: {action: string; actor: string; date: string; start: string; at: number}[]
}
type Operation = 'cancel' | 'reschedule'
const secondary = 'rounded-lg border border-line bg-white px-3 py-2 text-sm font-medium hover:bg-slate-50 disabled:opacity-50'
const displayDate = (date: string) => new Date(date+'T12:00:00').toLocaleDateString('en-GB',
  {weekday:'short', day:'numeric', month:'short', year:'numeric'})

async function request(action: string, visit?: Visit, day?: string, start?: string) {
  const res = await apiFetch('/api/runtime/appointments', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({action,reference:visit?.reference,version:visit?.version,day,start})
  })
  if (!res.ok) throw new Error(await apiErrorMessage(res))
  return res.json()
}

export default function BookingManager(){
  const dialog = useRef<HTMLDialogElement>(null)
  const [items,setItems] = useState<Visit[]>([])
  const [today,setToday] = useState('')
  const [filter,setFilter] = useState('confirmed')
  const [search,setSearch] = useState('')
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  const [notice,setNotice] = useState('')
  const [visit,setVisit] = useState<Visit|null>(null)
  const [op,setOp] = useState<Operation>('reschedule')
  const [day,setDay] = useState('')
  const [slots,setSlots] = useState<Slot[]|null>(null)
  const [start,setStart] = useState('')
  const filtered = items.filter(v=>(filter==='all'||filter===v.status) &&
    [v.reference,v.date,v.service,v.area].join(' ').toLowerCase().includes(search.trim().toLowerCase()))
  const sorted = filtered.sort((a,b)=>(a.date+a.start).localeCompare(b.date+b.start))

  async function run(fn:()=>Promise<void>){
    setBusy(true)
    setError('')
    setNotice('')
    try { await fn() }
    catch(e){ setError(e instanceof Error ? e.message : 'Unable to reach the calendar.') }
    finally { setBusy(false) }
  }

  async function load(){
    const data = await request('list')
    setToday(data.today)
    setItems(data.bookings)
  }
  function edit(v:Visit, action:Operation){
    setVisit(v); setOp(action); setDay(v.date); setStart(''); setSlots(null); setNotice(''); setError('')
  }
  function open(){
    setVisit(null); setFilter('confirmed'); setSearch(''); setItems([])
    dialog.current?.showModal()
    void run(load)
  }
  async function apply(){
    if(!visit) return
    const changed:Visit = await request(op,visit,day,start)
    setItems(list=>list.map(v=>v.reference===changed.reference?changed:v))
    setVisit(null); setFilter(changed.status); setSearch('')
    setNotice(op==='cancel'?'Appointment cancelled. The time is free again.':
      'Moved to '+displayDate(changed.date)+' at '+changed.start+'. The original time was released.')
  }

  return <>
    <button type="button" className="my-1 inline-flex items-center gap-1.5 text-sm font-semibold text-emerald-800 hover:underline" onClick={open}>
      <CalendarDays size={16}/>Manage appointments
    </button>
    <dialog ref={dialog} aria-label="Appointments" onCancel={e=>{if(busy)e.preventDefault()}}
      className="fixed inset-0 m-auto max-h-[88vh] w-[min(94vw,860px)] overflow-y-auto rounded-2xl border border-line bg-white p-0 text-left text-sm text-slate-900 shadow-xl backdrop:bg-slate-950/40">
      <div className="sticky top-0 flex items-center justify-between border-b border-line bg-white px-6 py-4">
        <div><h2 className="text-xl font-semibold">{!visit?'Appointments':op==='cancel'?'Cancel appointment':'Reschedule appointment'}</h2>
          <p className="text-xs text-slate-500">Merchant test calendar · Malaysia time (MYT)</p></div>
        <div className="flex gap-2">
          {!visit&&<button type="button" className={secondary} aria-label="Refresh appointments" disabled={busy} onClick={()=>run(load)}><RotateCw size={16}/></button>}
          <button type="button" aria-label="Close appointments" disabled={busy} className={secondary} onClick={()=>dialog.current?.close()}><X size={16}/></button>
        </div>
      </div>
      <div className="space-y-4 p-6">
        {error&&<p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">{error}</p>}
        {notice&&<p role="status" className="rounded-lg bg-emerald-50 p-3 text-emerald-900">{notice}</p>}
        {busy&&<p role="status">Checking calendar…</p>}
        {!visit?<>
          <div className="flex flex-wrap gap-2">
            <input aria-label="Find appointments" type="search" value={search} className="min-w-0 flex-1 rounded-lg border border-line p-2" placeholder="Code, date, service or area" onChange={e=>setSearch(e.target.value)}/>
            <select aria-label="Booking status" value={filter} className={secondary} onChange={e=>setFilter(e.target.value)}>
              <option value="confirmed">Upcoming</option><option value="past">Past</option><option value="cancelled">Cancelled</option><option value="all">All bookings</option>
            </select>
          </div>
          {!busy&&!sorted.length&&!error&&<div className="rounded-xl bg-slate-50 p-6 text-center">
            <p className="font-semibold">No matching appointments</p>
            <p className="mt-1 text-slate-600">{items.length?'Try another filter.':'Confirm a time in Test chat to see it here. Temporary holds are excluded.'}</p></div>}
          {sorted.map(v=><article key={v.reference} className="flex flex-wrap items-start justify-between gap-4 rounded-xl border border-line p-4">
            <div>
              <p className="font-semibold">{displayDate(v.date)} · {v.start}–{v.end}</p>
              <p className="mt-1">{v.service} · {v.area}</p>
              <p className="mt-1 text-xs text-slate-500">{v.reference} · {v.status}</p>
              <details className="mt-2 text-xs"><summary className="cursor-pointer text-emerald-800">Booking history</summary>
                {v.events.map((a,i)=><p key={i} className="mt-1">{a.action} by {a.actor} · {a.date} {a.start}</p>)}</details>
            </div>
            {v.status==='confirmed'&&<div className="flex gap-2">
              <button type="button" disabled={busy} className={secondary} onClick={()=>edit(v,'reschedule')}>Reschedule</button>
              <button type="button" disabled={busy} className={secondary+' text-red-700'} onClick={()=>edit(v,'cancel')}>Cancel</button></div>}
          </article>)}
        </>:<>
          <div className="rounded-xl bg-slate-50 p-4"><p className="font-semibold">{visit.service} · {visit.area}</p>
            <p>{displayDate(visit.date)} · {visit.start}–{visit.end}</p><p className="text-xs text-slate-500">{visit.reference}</p></div>
          {op==='cancel'?<p>Cancel this visit and release its time? The history will remain available.</p>:<>
            <p>Choose a new time. The original appointment stays in place until the move succeeds.</p>
            <div className="flex flex-wrap items-end gap-3">
              <label className="grid gap-1">New date<input type="date" disabled={busy} min={today} className={secondary} value={day} onChange={e=>{setDay(e.target.value);setStart('');setSlots(null)}}/></label>
              <button type="button" disabled={busy||!day||day<today} className={secondary} onClick={()=>run(async()=>{setStart('');setSlots((await request('options',visit,day)).options)})}>Check times</button>
            </div>
            {slots?.length===0&&<p>No other times available. Try a different day.</p>}
            <div className="flex flex-wrap gap-2">{slots?.map(s=><button type="button" key={s.start} disabled={busy} aria-pressed={start===s.start}
              className={start===s.start?'rounded-lg bg-emerald-800 px-3 py-2 text-white':secondary} onClick={()=>setStart(s.start)}>{s.start}–{s.end}</button>)}</div>
            {start&&<p className="font-semibold">New visit · {displayDate(day)} at {start}</p>}
          </>}
          <div className="flex justify-end gap-2">
            <button type="button" disabled={busy} className={secondary} onClick={()=>{setVisit(null);void run(load)}}>Back</button>
            <button type="button" disabled={busy||(op==='reschedule'&&!start)} onClick={()=>run(apply)}
              className={'rounded-lg px-4 py-2 font-semibold text-white disabled:opacity-40 '+(op==='cancel'?'bg-red-700':'bg-emerald-800')}>
              {op==='cancel'?'Confirm cancellation':'Confirm move'}</button>
          </div>
        </>}
      </div>
    </dialog>
  </>
}
