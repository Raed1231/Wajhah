import { useEffect, useState } from 'react'
import { readyFacts } from './ready.js'
import { fetchServiceGuidance, GUIDANCE_GROUPS, REQUEST_TIMEOUT_MS, guidanceSubmissionSupport, selectChannelGuidance } from './api.js'

function SourceLinks({ ids, sources, url, t }) {
  const links = ids.map((id) => sources.find((candidate) => candidate.id === id)).filter((source) => source?.url)
  if (!links.length && !url) return null
  return <p className="guidance-source-links"><span>{t.verificationVerified}:</span>{links.map((source) => <a key={source.id} href={source.url} target="_blank" rel="noopener noreferrer" dir="auto">{source.title}</a>)}{url && <a href={url} target="_blank" rel="noopener noreferrer">{t.guidanceChannel}</a>}</p>
}

const ANY_PICK = '(أي خيار)'

// "If you pick «فرد»: it also asks for …", for each pick seen, and the picks nobody has tried yet.
function Branches({ field, t }) {
  if (!field.branches.length) return null
  const known = new Set(field.branches.map((branch) => branch.option))
  // ANY_PICK: a list whose choices come from the authority's server; what any pick brings up.
  const unknown = known.has(ANY_PICK) ? [] : field.options.filter((option) => !known.has(option))
  return <ul className="observed-branches">
    {field.branches.map((branch) => <li key={branch.option}>{branch.option === ANY_PICK ? t.observedAnyPick : <>{t.observedIfPick} «<bdi>{branch.option}</bdi>»</>}: {branch.adds.length
      ? <>{t.observedAlsoAsks} <span dir="auto">{branch.adds.map((add) => add.label + (add.required ? ' *' : '')).join(t.listSep)}</span>
        {branch.adds.map((add) => <Branches key={add.label} field={add} t={t} />)}</>
      : t.observedNothingMore}</li>)}
    {unknown.length > 0 && <li className="observed-detail">{t.observedUnknown}: <span dir="auto">{unknown.map((option) => `«${option}»`).join(t.listSep)}</span></li>}
  </ul>
}

function ObservedForm({ form, t }) {
  const required = form.fields.filter((field) => field.required)
  const optional = form.fields.filter((field) => !field.required)
  const sectioned = form.sections.length > 1
  const describe = (field) => <li key={`${field.section}|${field.label}`}><span dir="auto">{field.label}</span>
    {sectioned && field.section && <span className="observed-detail"> · <bdi>{field.section}</bdi></span>}
    {field.options.length > 0 && <span className="observed-detail"> · {t.observedChoose}: <span dir="auto">{field.options.join(t.listSep)}</span></span>}
    {field.max_length && <span className="observed-detail"> · {field.max_length} {t.observedMax}</span>}
    <Branches field={field} t={t} /></li>
  return <section className="observed-form" aria-labelledby="observed-heading">
    <h3 id="observed-heading">{t.observedTitle}</h3>
    {t.observedAsOnSite && <p className="observed-detail">{t.observedAsOnSite}</p>}
    {form.route.length > 0 && <p className="observed-route">{t.observedRoute}: {form.route.map((step, index) => <span key={index}>{index > 0 && ' ← '}«<bdi>{step}</bdi>»</span>)}</p>}
    {sectioned && <p className="observed-route">{t.observedSections}: {form.sections.map((name, index) => <span key={name}>{index > 0 && ' ← '}«<bdi>{name}</bdi>»</span>)}</p>}
    {required.length > 0 && <><h4>{t.observedRequired}</h4><ul>{required.map(describe)}</ul></>}
    {optional.length > 0 && <><h4>{t.observedOptional}</h4><ul>{optional.map(describe)}</ul></>}
    <p className="observed-note">{t.observedNote(form.last_seen, form.observations)}</p>
  </section>
}

// The form's map, for someone who will fill it without the extension: which complaint type, each section's fields
// (required or not, the choices), and what a choice brings up.
function FormGuide({ guide, t }) {
  if (!guide) return null
  return <section className="form-guide" aria-labelledby="form-guide-heading">
    <h3 id="form-guide-heading">{t.guideTitle(guide.form_title)}</h3>
    {guide.way.length > 0 && <p className="observed-route">{t.observedRoute}: {guide.way.map((step, index) => <span key={step}>{index > 0 && ' ← '}<bdi>{step}</bdi></span>)}</p>}
    {guide.note && <p className="guide-note" dir="auto">{guide.note}</p>}
    {guide.types && guide.types.groups.length > 0 && <div className="guide-block">
      <h4>{t.guideTypes}</h4>{guide.types.help && <p className="observed-detail">{guide.types.help}</p>}
      {guide.types.groups.map((group) => <details key={group.name} className="guide-group"><summary>{group.name}<span>{group.items.length}</span></summary><ul>{group.items.map((item) => <li key={item} dir="auto">{item}</li>)}</ul></details>)}
    </div>}
    <div className="guide-block"><h4>{t.guideSections}</h4>
      <ol className="guide-sections">{guide.sections.map((section) => <li key={section.name}><strong>{section.name}</strong>
        <ul>{section.fields.map((field) => <li key={field.label}><span dir="auto">{field.label}</span> <span className={`requirement-label ${field.required ? '' : 'requirement-optional'}`}>{field.required ? t.requirementMANDATORY : t.requirementOPTIONAL}</span>
          {field.choices.length > 0 && <span className="observed-detail"> · {t.observedChoose}: <span dir="auto">{field.choices.join(t.listSep)}</span></span>}
          {field.note && <p className="observed-detail" dir="auto">{field.note}</p>}</li>)}</ul></li>)}</ol>
    </div>
    {guide.branches.length > 0 && <div className="guide-block"><h4>{t.guideBranches}</h4>
      <ul className="guide-branches">{guide.branches.map((branch) => <li key={branch.when}><strong dir="auto">{t.observedIfPick} {branch.when}</strong>{branch.adds.length > 0 && <>: {t.observedAlsoAsks} <span dir="auto">{branch.adds.join(t.listSep)}</span></>}{branch.note && <span className="observed-detail"> {branch.note}</span>}</li>)}</ul>
    </div>}
    <p className="observed-note">{t.guideSource(guide.mapped_at)}</p>
  </section>
}

function ReadyBox({ form, needs, t }) {
  const facts = readyFacts(form, needs)
  if (!facts.total && !facts.needs.length) return null
  return <div className="ready">
    <h3>{t.readyTitle}</h3>
    {facts.total > 0 && <p>{t.readyFields(facts.total, facts.required)}</p>}
    {facts.total > 0 && <p className="muted">{t.readyTime(facts.minutes)}</p>}
    {facts.needs.length > 0 && <p>{t.readyNeeds} <span dir="auto">{facts.needs.join(t.listSep)}</span></p>}
  </div>
}

const sourceKey = (item) => `${item.source_ids.join('|')}#${item.url || ''}`

function GuidanceItems({ items, sources, ordered, showRequirement, t }) {
  const List = ordered ? 'ol' : 'ul'
  // When every item repeats the same note or the same sources, say it once for the whole list.
  const shared = (key) => items.length > 1 && items[0][key] && items.every((item) => item[key] === items[0][key]) ? items[0][key] : ''
  const sharedText = shared('description')
  const sharedScope = shared('scope')
  const sharedSources = items.length > 1 && items.every((item) => sourceKey(item) === sourceKey(items[0]))
  return <>
    {(sharedText || sharedScope) && <p className="guidance-shared" dir="auto">{[sharedText, sharedScope].filter(Boolean).join(' ')}</p>}
    <List className="guidance-items">{items.map((item) => <li key={item.id} value={ordered && Number.isInteger(item.order) ? item.order : undefined}>
      <div className="guidance-item-heading"><strong dir="auto">{item.title}</strong>{showRequirement && item.requirement_status !== 'NOT_APPLICABLE' && <span className={`requirement-label requirement-${item.requirement_status.toLowerCase()}`}>{t[`requirement${item.requirement_status}`]}</span>}</div>
      {item.description && !sharedText && <p dir="auto">{item.description}</p>}
      {item.conditions && <p className="guidance-context" dir="auto"><strong>{t.guidanceConditions}: </strong>{item.conditions}</p>}
      {item.scope && !sharedScope && <p className="guidance-context" dir="auto">{item.scope}</p>}
      {!sharedSources && <SourceLinks ids={item.source_ids} sources={sources} url={item.url} t={t} />}
    </li>)}</List>
    {sharedSources && <SourceLinks ids={items[0].source_ids} sources={sources} url={items[0].url} t={t} />}
  </>
}

export default function ServiceGuidance({ serviceId, language, revision, t }) {
  const [attempt, setAttempt] = useState(0)
  const [resource, setResource] = useState(null)
  const [selection, setSelection] = useState(null)
  const resourceKey = `${serviceId}:${language}:${revision}:${attempt}`
  const current = resource?.key === resourceKey ? resource : null

  useEffect(() => {
    if (!serviceId) return undefined
    let active = true
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort('timeout'), REQUEST_TIMEOUT_MS)
    fetchServiceGuidance({ serviceId, language, signal: controller.signal }).then((data) => {
      if (active && !controller.signal.aborted) setResource({ key: resourceKey, data })
    }).catch((error) => {
      if (active) setResource({ key: resourceKey, error: controller.signal.reason === 'timeout' ? 'guidanceTimeout' : error.code || 'network' })
    }).finally(() => clearTimeout(timeout))
    return () => { active = false; clearTimeout(timeout); controller.abort('cleanup') }
  }, [serviceId, language, resourceKey])

  if (!serviceId) return null
  const data = current?.data
  const submissionSupport = data ? guidanceSubmissionSupport(data) : null
  const selected = data ? selectChannelGuidance(data, selection?.serviceId === serviceId ? selection.channelId : null) : null
  const unverified = data ? GUIDANCE_GROUPS.flatMap((group) => data.unverified_items[group]) : []
  const sourceIds = new Set(data ? GUIDANCE_GROUPS.flatMap((group) => data[group].flatMap((item) => item.source_ids)) : [])
  return <section className="service-guidance guidance-card" aria-labelledby="guidance-heading" aria-busy={!current}>
    <header className="tool-heading"><h2 id="guidance-heading">{t.guidanceTitle}</h2><p className="tool-intro">{t.guidanceIntro}</p></header>
    {!current && <p className="tool-status" role="status">{t.guidanceLoading}</p>}
    {current?.error && <div className="tool-error" role="alert"><p>{t[current.error] || t.guidanceUnavailable}</p><button className="text-button" type="button" onClick={() => setAttempt((value) => value + 1)}>{t.guidanceRetry}</button></div>}
    {data && <>
      <ReadyBox form={data.observed_form} needs={selected.prerequisites} t={t} />
      <FormGuide guide={data.form_guide} t={t} />
      {data.service_scope && <div className="guidance-scope"><h3>{t.guidanceServiceScope}</h3><p lang={data.service_scope_language} dir="auto">{data.service_scope}</p></div>}
      {data.reviewed_at && <p className="guidance-reviewed">{t.guidanceReviewed}: <bdi>{data.reviewed_at}</bdi></p>}
      {(data.gaps.length > 0 || unverified.length > 0) && <p className="notice">{t.guidanceGaps}</p>}
      {data.observed_form && <ObservedForm form={data.observed_form} t={t} />}
      {data.channels.length > 1 && <div className="guidance-channel-select">
        <label htmlFor="guidance-channel">{t.guidanceSelectChannel}</label>
        <select id="guidance-channel" value={selected.channel.id} onChange={(event) => setSelection({ serviceId, channelId: event.target.value })}>
          {data.channels.map((channel) => <option key={channel.id} value={channel.id}>{channel.title}</option>)}
        </select>
      </div>}
      {selected.channel && <p className="guidance-selected-channel">{t.guidanceStepsFor}: <bdi>{selected.channel.title}</bdi></p>}
      {GUIDANCE_GROUPS.map((group) => {
        const channelGroup = group === 'prerequisites' || group === 'steps'
        const items = channelGroup ? selected[group] : data[group]
        const emptyText = channelGroup && selected.channel ? t.guidanceChannelNotDocumented : t.guidanceNotDocumented
        return <details className="guidance-section" key={group} open={group === 'steps' || (group === 'documents' && items.length > 0)}>
          <summary>{t[`guidance_${group}`]}</summary>
          {items.length > 0 ? <GuidanceItems items={items} sources={data.sources} ordered={group === 'steps'} showRequirement={['prerequisites', 'information', 'documents'].includes(group)} t={t} /> : <p className="guidance-empty">{emptyText}</p>}
        </details>
      })}
      {(selected.unassignedPrerequisites.length > 0 || selected.unassignedSteps.length > 0) && <details className="guidance-section">
        <summary>{t.guidanceUnassigned}</summary>
        <p className="guidance-empty">{t.guidanceUnassignedHelp}</p>
        {selected.unassignedPrerequisites.length > 0 && <GuidanceItems items={selected.unassignedPrerequisites} sources={data.sources} showRequirement t={t} />}
        {selected.unassignedSteps.length > 0 && <GuidanceItems items={selected.unassignedSteps} sources={data.sources} ordered t={t} />}
      </details>}

      {unverified.length > 0 && <details className="guidance-section unverified-guidance"><summary>{t.guidanceUnverified}<span>{unverified.length}</span></summary><p className="guidance-empty">{t.guidanceUnverifiedHelp}</p><ul className="guidance-items">{unverified.map((item, index) => <li key={`${item.id}-${index}`}><strong dir="auto">{item.title}</strong><span className="verification-label">{t[`verification${item.verification_status}`]}</span>{item.description && <p dir="auto">{item.description}</p>}{item.conditions && <p className="guidance-context" dir="auto"><strong>{t.guidanceConditions}: </strong>{item.conditions}</p>}{item.scope && <p className="guidance-context" dir="auto">{item.scope}</p>}<div className="guidance-source-links">{item.source_ids.map((id) => { const source = data.sources.find((candidate) => candidate.id === id); return source?.url ? <a key={id} href={source.url} target="_blank" rel="noopener noreferrer">{source.title}</a> : null })}</div></li>)}</ul></details>}
      {data.gaps.length > 0 && <details className="guidance-section"><summary>{t.guidanceMissing}</summary><ul className="guidance-items">{data.gaps.map((gap, index) => <li key={gap.id || index}><strong dir="auto">{gap.title}</strong><p dir="auto">{gap.reason}</p></li>)}</ul></details>}
      {sourceIds.size > 0 && <details className="guidance-section"><summary>{t.guidanceSources}</summary><ul className="guidance-items">{data.sources.filter((source) => sourceIds.has(source.id)).map((source) => <li key={source.id}><a href={source.url} target="_blank" rel="noopener noreferrer">{source.title}</a>{source.accessed_at && <p className="guidance-context">{t.guidanceSourceDate}: <bdi>{source.accessed_at}</bdi></p>}</li>)}</ul></details>}
      <details className="guidance-section guidance-automation"><summary>{t.guidanceAutomation}</summary><p className="guidance-context">{t.guidanceRecordedStatus}: <bdi>{submissionSupport.status === 'UNKNOWN' ? t.guidanceAutomationUnknown : submissionSupport.status}</bdi> <span className="verification-label">{t[`verification${submissionSupport.verification_status}`]}</span></p><p className="guidance-source-links">{submissionSupport.sources.map((source) => <a key={source.id} href={source.url} target="_blank" rel="noopener noreferrer" dir="auto">{source.title}</a>)}</p></details>
      <p className="guidance-manual">{t.guidanceManualOnly}</p>
    </>}
  </section>
}
