import React, { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { briefSections, highlightParts, initialForm, questionGroups, toMarkdown } from './report.js'
import './style.css'

const API = 'http://127.0.0.1:8000/api'
const stepLabels = ['Target', 'Company', 'Documents', 'Preparation']
const sourceGroups = [['company', 'Company research'], ['exact-role', 'Exact-role postings'], ['related-role', 'Related-role postings']]
const reportRefs = { R1: 'Requirement basis and coverage', R2: 'Evidenced skills', R3: 'Related skills and gaps',
  R4: 'Study plan', R5: 'Interview and project preparation' }

async function request(path, method = 'POST', body, file = false) {
  let response
  try {
    response = await fetch(API + path, { method,
      ...(body === undefined ? {} : { headers: { 'Content-Type': file ? 'application/octet-stream' : 'application/json' },
        body: file ? body : JSON.stringify(body) }),
    })
  } catch {
    throw new Error('Could not reach the local backend. Check that FastAPI is running on port 8000.')
  }
  if (response.status === 204) return
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const message = Array.isArray(data.detail) ? data.detail.map(item => item.field + ': ' + item.message).join(' · ') : data.detail
    throw new Error(message || 'The request could not be completed.')
  }
  return data
}

function Note({ children, user = false }) {
  return <div className={'message' + (user ? ' user' : '')}>
    <span className="avatar" aria-hidden="true">{user ? 'U' : 'P'}</span>
    <div><div className="speaker">{user ? 'You' : 'Placement Assistant'}</div>
      <div className="message-content">{children}</div></div>
  </div>
}

function Rows({ items, empty = 'None found.' }) {
  return items.length ? <ul>{items.map((item, index) => <li key={index}>{item}</li>)}</ul>
    : <p className="muted">{empty}</p>
}

function SourceLinks({ ids, sources }) {
  return <span className="citations" aria-label="Sources">{ids.map(id => {
    const source = sources.find(item => item.id === id)
    return source ? <a key={id} href={source.url} target="_blank" rel="noreferrer">{id}</a>
      : <a key={id} href={'#' + id} title={reportRefs[id]} onClick={() => { document.getElementById("report-details").open = true }}>{id}</a>
  })}</span>
}

function Report({ data }) {
  function download() {
    const href = URL.createObjectURL(new Blob([toMarkdown(data)], { type: 'text/markdown;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = href
    link.download = 'placement-preparation.md'
    link.click()
    setTimeout(() => URL.revokeObjectURL(href), 1000)
  }
  return <article className="report">
    <div className="report-head">
      <div><h2>{data.role}</h2><p>{data.company}</p></div>
      <button className="secondary" onClick={download}>Download Markdown</button>
    </div>
    <div className="brief">
      {briefSections(data.brief).map(section => <section key={section.id} id={section.id}>
        <h3>{section.title}</h3>
        {section.basis && <p className="muted">{section.basis}</p>}
        {section.notes?.map(note => <p className="notice" key={note}>{note}</p>)}
        {section.bullets.map((bullet, i) => <React.Fragment key={i}>
          {bullet.group && bullet.group !== section.bullets[i - 1]?.group && <h4>{bullet.group}</h4>}
          <div className="point"><span>{i + 1}.</span><div>
            {highlightParts(bullet.text, bullet.keywords).map((part, index) =>
              index % 2 ? <strong key={index}>{part}</strong> : part)}
            <SourceLinks ids={bullet.source_ids} sources={data.sources} />
          </div></div>
        </React.Fragment>)}
      </section>)}
    </div>
    <details className="pipeline">
      <summary>How this answer was generated</summary>
      <dl>
        <dt>LLM used</dt><dd>{data.pipeline.models.map((name, i) => data.pipeline.providers[i] + ' · ' + name).join(', ') || 'No validated model output available'}</dd>
        <dt>Embedding model</dt><dd>{data.pipeline.embedding_model || 'Vector ranking unavailable'}</dd>
        <dt>Research sources</dt><dd>{data.sources.length}</dd>
        <dt>Document chunks</dt><dd>{data.pipeline.available} available · {data.pipeline.retrieved.length} retrieved</dd>
      </dl>
      <Rows items={data.sources.map(source => <a href={source.url} target="_blank" rel="noreferrer">{source.id} · {source.title}</a>)} />
      {data.pipeline.retrieved.length > 0 && <Rows items={data.pipeline.retrieved.map(item => <>
        {item.section} · {item.title}{item.score !== null && ' · cosine ' + item.score.toFixed(3)}
        {item.source_id && <SourceLinks ids={[item.source_id]} sources={data.sources} />}
      </>)} />}
    </details>
    <ReportDetails data={data} />
  </article>
}

function ReportDetails({ data }) {
  const { coverage, preparation, sources } = data
  return <details className="report-details" id="report-details">
    <summary>View detailed preparation</summary>
    <section aria-labelledby="company-facts">
      <h3 id="company-facts">Supporting passages</h3>
      <Rows items={data.facts.map(fact => <><strong>{fact.category}.</strong> {fact.quote || fact.text}{fact.support && " … " + fact.support} <SourceLinks ids={fact.source_ids} sources={sources} /></>)}
        empty="No sourced company summary is available. Review any official excerpts below." />
      {data.notices.length > 0 && <div className="notice"><Rows items={data.notices} /></div>}
    </section>
    <section id="R1">
      <div className="row-title"><h3>Keyword coverage</h3><strong className="score">
        {coverage.total ? coverage.matched + ' / ' + coverage.total : 'Not available'}</strong></div>
      <p>{data.basis}{coverage.total > 0 && ' · ' + coverage.percent + '%'}</p>
      <p className="muted">A preparation check based on the extracted requirements.</p>
      <details open={coverage.total <= 10}><summary>Requirements used</summary><Rows items={coverage.requirements} /></details>
    </section>
    <section id="R2"><h3>Requirements evidenced</h3>
      <Rows items={data.matched.map(item => <><strong>{item.requirement}</strong><blockquote>{item.evidence}</blockquote></>)} />
    </section>
    <section id="R3"><h3>Related skills requiring verification</h3>
      <Rows items={data.related.map(item => <><strong>{item.requirement}</strong> · Related experience with {item.skill}<blockquote>{item.evidence}</blockquote></>)} />
      <h3>Requirements not evidenced</h3><Rows items={data.gaps} />
    </section>
    <section><h3>Resume text checks</h3>
      <div className="tags">{Object.entries(data.sections).map(([name, found]) =>
        <span key={name} className={found ? 'tag found' : 'tag'}>{name} · {found ? 'found' : 'not detected'}</span>)}</div>
      <details><summary>Extraction preview</summary><pre>{data.preview}</pre></details>
    </section>
    <section id="R4"><h3>{data.days}-day study plan</h3>
      <Rows items={preparation.schedule.map(item => <><strong>{item.days}.</strong> {item.task}</>)} />
      <h3>Practice priorities</h3>
      <Rows items={['High', 'Medium', 'Low'].flatMap(priority => preparation.study
        .filter(item => item.priority === priority).map(item => <><strong>{item.priority} · {item.topic}.</strong> {item.exercise}</>))} />
    </section>
    <section id="R5"><h3>Projects and resume wording</h3>
      <h4>Relevant projects</h4>
      <Rows items={preparation.projects.map(item => <><blockquote>{item.original}</blockquote>{item.suggestion}</>)} />
      <h4>Suggested bullet revisions</h4>
      <Rows items={preparation.rewrites.map(item => <><blockquote>{item.original}</blockquote>{item.suggestion}</>)} />
      <h3>Interview practice</h3>
      {questionGroups.map(([key, title]) => <details key={key}><summary>{title}</summary><Rows items={preparation[key]} /></details>)}
    </section>
    <section><h3>Sources</h3>
      {sourceGroups.map(([kind, title]) =>
        <div key={kind}><h4>{title}</h4><Rows items={sources.filter(item => item.kind === kind).map(item => <>
          <a href={item.url} target="_blank" rel="noreferrer">{item.id} · {item.title}</a>
          <div className="muted">Retrieved {item.retrieved}{item.posting_date && ' · Posted ' + item.posting_date}
            {!item.posting_date && item.page_date && ' · Page date ' + item.page_date}</div>
          <p>{item.excerpt}</p></>)} empty="None verified." /></div>)}
    </section>
  </details>
}

function DocumentInput({ label, value, onChange, upload, formats, busy }) {
  return <div className="document">
    <label>{label}<textarea value={value} disabled={busy} rows="5" maxLength="8000" required
      placeholder={'Paste ' + label.toLowerCase() + ' text here'} onChange={event => onChange(event.target.value)} /></label>
    <label className="file-label">Upload {formats}<input type="file" accept={formats} disabled={busy}
      onChange={event => { if (event.target.files[0]) upload(event.target.files[0]); event.target.value = '' }} /></label>
    {value.trim() && <details><summary>Text preview</summary><pre>{value.slice(0, 600)}</pre></details>}
  </div>
}

function App() {
  const [form, setForm] = useState(initialForm)
  const [stage, setStage] = useState(0)
  const [candidates, setCandidates] = useState([])
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)
  const [question, setQuestion] = useState('')
  const [thread, setThread] = useState([])
  const set = (key, value) => setForm(previous => ({ ...previous, [key]: value }))

  async function run(label, action) {
    setBusy(label)
    setError('')
    try { await action() } catch (problem) { setError(problem.message) }
    finally { setBusy('') }
  }

  function discovery(event) {
    event.preventDefault()
    run('Looking for official company websites…', async () => {
      const data = await request('/discover', 'POST', { company: form.company })
      setCandidates(data.candidates)
      setNotice(data.notice)
      setStage(1)
    })
  }

  function choose(website) {
    set('website', website)
    setStage(2)
    setError('')
  }

  function upload(key, file) {
    run('Extracting document text…', async () => {
      const extension = file.name.split('.').pop().toLowerCase()
      if (!(key === 'resume' ? ['txt', 'pdf', 'docx'] : ['txt', 'pdf']).includes(extension))
        throw new Error('Choose a supported file type.')
      if (file.size > 2 * 1024 * 1024) throw new Error('Choose a file of 2 MB or less.')
      const extracted = await request('/extract/' + extension, 'POST', file, true)
      set(key, extracted.text)
    })
  }

  function analyse(event) {
    event.preventDefault()
    run('Starting research…', async () => {
      const run_id = crypto.randomUUID()
      let active = true
      const timer = setInterval(async () => {
        const step = await request('/progress/' + run_id, 'GET').catch(() => null)
        if (active && step?.stage) setBusy(step.stage)
      }, 2000)
      let data
      try {
        data = await request('/analyse', 'POST', { ...form, confirmed: true, run_id,
          jd: form.mode === 'jd' ? form.jd : null, days: form.days ? Number(form.days) : null })
      } finally {
        active = false
        clearInterval(timer)
      }
      setResult(data)
      setStage(3)
      setForm(previous => ({ ...previous, resume: '', jd: '' }))
    })
  }

  function followUp(event) {
    event.preventDefault()
    const text = question.trim()
    if (text.length < 2) return
    run('Looking through the current report…', async () => {
      const answer = await request('/sessions/' + result.session_id + '/follow-up', 'POST', { question: text })
      setThread(previous => [...previous, { question: text, ...answer }])
      setQuestion('')
    })
  }

  function reset() {
    run('Starting a new session…', async () => {
      try {
        if (result) await request('/sessions/' + result.session_id, 'DELETE')
      } finally {
        setForm(initialForm())
        setStage(0)
        setResult(null)
        setThread([])
        setCandidates([])
        setNotice('')
        setQuestion('')
      }
    })
  }

  return <div className="site">
    <header className="topbar"><div className="brand"><span className="mark" aria-hidden="true">↗</span>
      <span>Placement Readiness<span className="brand-sub">Interview preparation workspace</span></span></div>
      {stage > 0 && <button className="secondary" disabled={!!busy} onClick={reset}>{stage === 3 ? 'New session' : 'Change target'}</button>}
    </header>
    <main className="workspace">
      <aside>
        <div className="intro"><p className="eyebrow">Interview workspace</p><h1>Prepare for your next role<span>.</span></h1>
          <p>Research a company, compare your experience with the role, and build a study plan.</p></div>
        <nav aria-label="Preparation progress"><ol>{stepLabels.map((label, index) =>
          <li key={label} aria-current={index === stage ? 'step' : undefined} className={index === stage ? 'current' : index < stage ? 'done' : ''}>
            <span aria-hidden="true">{index < stage ? '✓' : index + 1}</span>{label}</li>)}</ol></nav>
        <div className="privacy"><strong>Private documents stay local</strong>
          <p>Ollama handles your resume, job description and follow-ups. Public company research uses Tavily and NVIDIA when configured.</p></div>
      </aside>
      <div className="conversation">
        <Note>Which company and role are you preparing for?</Note>
        {stage === 0 && <form className="card" onSubmit={discovery}>
          <div className="fields"><label>Company name<input required disabled={!!busy} maxLength="100" value={form.company}
            placeholder="e.g. NVIDIA" onChange={e => set('company', e.target.value)} /></label>
            <label>Target role<input required disabled={!!busy} maxLength="100" value={form.role}
              placeholder="e.g. Applied AI Intern" onChange={e => set('role', e.target.value)} /></label></div>
          <fieldset disabled={!!busy}><legend>What do you have?</legend><div className="options">
            <label><input type="radio" checked={form.mode === 'jd'} onChange={() => set('mode', 'jd')} /> A job description</label>
            <label><input type="radio" checked={form.mode === 'role'} onChange={() => set('mode', 'role')} /> Just the role title</label>
          </div></fieldset>
          <button className="primary" disabled={!!busy}>Find company <span aria-hidden="true">→</span></button>
        </form>}
        {stage > 0 && <Note user>{form.role} at {form.company} · {form.mode === 'jd' ? 'Job description available' : 'Role title only'}</Note>}
        {stage === 1 && <>
          <Note>{notice || 'Confirm the correct website before we research the company.'}</Note>
          <div className="candidates">{candidates.map(item => <div className="card candidate" key={item.website}>
            <strong>{item.name}</strong><a href={item.source} target="_blank" rel="noreferrer">{item.website}</a>
            <p>{item.industry || "Industry unverified"} · {item.location || "Location unverified"}</p>
            {item.snippet && <p>{item.snippet}</p>}
            <button className="secondary" onClick={() => choose(item.website)}>Select this company</button>
          </div>)}</div>
          <form className="card" onSubmit={event => { event.preventDefault(); choose(form.website) }}>
            <label>Official website<input type="url" required maxLength="250" value={form.website}
              placeholder="https://company.com" onChange={event => set('website', event.target.value)} /></label>
            <button className="primary">Confirm website <span aria-hidden="true">→</span></button>
          </form>
        </>}
        {stage >= 2 && <Note user>Confirmed website · {form.website}</Note>}
        {stage === 2 && <>
          <Note>Add your resume{form.mode === 'jd' ? ' and the job description' : ''}. Review the extracted text before you continue.</Note>
          <form className="card" onSubmit={analyse}>
            <DocumentInput label="Resume" value={form.resume} onChange={text => set('resume', text)}
              formats=".txt,.pdf,.docx" busy={!!busy} upload={file => upload('resume', file)} />
            {form.mode === 'jd' && <DocumentInput label="Job description" value={form.jd} onChange={text => set('jd', text)}
              formats=".txt,.pdf" busy={!!busy} upload={file => upload('jd', file)} />}
            <label className="days">Days before the interview <span className="muted">(optional)</span><input type="number" min="1" max="60"
              placeholder="7" value={form.days} onChange={e => set('days', e.target.value)} /></label>
            <button className="primary" disabled={!!busy}>Build preparation report <span aria-hidden="true">→</span></button>
          </form>
        </>}
        {result && <>
          <Report data={result.report} />
          {thread.map((entry, index) => <React.Fragment key={index}>
            <Note user>{entry.question}</Note>
            <Note>{entry.answer} <SourceLinks ids={entry.source_ids} sources={result.report.sources} /></Note>
          </React.Fragment>)}
          <form className="card follow-up" onSubmit={followUp}>
            <label>Ask about this report<input required minLength="2" maxLength="600" value={question}
              onChange={e => setQuestion(e.target.value)} placeholder="What should I practise first?" /></label>
            <button className="primary" disabled={!!busy}>Send <span aria-hidden="true">↑</span></button>
          </form>
        </>}
        {busy && <p role="status" className="notice">{busy}</p>}
        {error && <p role="alert" className="error">{error}</p>}
      </div>
    </main>
  </div>
}

createRoot(document.getElementById('root')).render(<App />)
