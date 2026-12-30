import {createRoot} from 'react-dom/client'
import {ReactFlowProvider} from '@xyflow/react'
import Canvas from '@/components/builder/Canvas'
import TestChat from '@/components/builder/TestChat'
import SettingsPanel from '@/components/builder/SettingsPanel'
import {IssuesProvider} from '@/components/builder/WorkflowChecks'
import {useBuilderStore} from '@/lib/workflow/builderStore'
import {useTestRunStore} from '@/lib/workflow/testRunStore'
import {appointmentTemplate} from '@/lib/workflow/templates'
import examples from '@/lib/workflow/merchantExamples.json'
import {createNode, newId} from '@/lib/workflow/nodeMeta'

const {name,flow} = appointmentTemplate(false,null)
const profile = new URLSearchParams(location.search).get('profile')
const example = examples.find(p=>p.industry===profile)
if (example) Object.assign(flow.nodes.find(n=>n.type==='appointment').data,example)
const demo = new URLSearchParams(location.search).get('mode') === 'handoff'
if (demo) {
  const intro = createNode('llm', {x:0, y:145})
  intro.data = {persona:'Friendly local service receptionist',
    instructions:'Ask only whether to check times. Use exactly “Nak saya semak slot yang ada?” for Malay or “Shall I check available times?” for English.'}
  const visit = flow.nodes.find(n=>n.type==='appointment')
  visit.position.y = 355
  flow.nodes.push(intro)
  flow.edges[0].target = intro.id
  flow.edges.push({id:newId('edge'), source:intro.id, target:visit.id, sourceHandle:null, targetHandle:null})
}
useBuilderStore.getState().loadTemplate(name, flow)
useTestRunStore.getState().setOpen(true)
function Preview(){
  const {open,setOpen} = useTestRunStore()
  return <ReactFlowProvider><IssuesProvider>
    <main className="flex h-screen flex-col">
      <header className="flex items-center justify-between border-b border-line p-4">
        <div><strong>{demo?'AI Reply → Appointment':'Manglish appointment'}</strong>
          <p className="text-xs text-muted">Local preview · Test calendar only · Release holds before switching.</p></div>
        <select aria-label="Try a business in a new tab" className="rounded-lg border px-3 py-2 text-sm" value="" onChange={e=>{
          const url=new URL(location.href)
          url.searchParams.set('profile',e.target.value)
          window.open(url.href,'_blank','noopener,noreferrer')
        }}>
          <option value="" disabled>{example?.business || 'Try a business'} (new tab)</option>
          {examples.map(p=><option key={p.industry}>{p.industry}</option>)}
        </select>
        <a className="rounded-lg border border-line px-3 py-2 text-sm" href={demo?'/':'/?mode=handoff'} target="_blank" rel="noreferrer">
          {demo?'Open direct booking':'Try AI handoff'}
        </a>
        <button className="rounded-lg bg-black px-4 py-2 text-white" onClick={()=>setOpen(!open)}>{open?'Settings':'Test chat'}</button>
      </header>
      <div className="flex min-h-0 flex-1"><div className="min-w-0 flex-1"><Canvas/></div>
        {open?<TestChat/>:<SettingsPanel/>}</div>
    </main>
  </IssuesProvider></ReactFlowProvider>
}
createRoot(document.getElementById('root')).render(<Preview/>)
