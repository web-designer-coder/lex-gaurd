import { useEffect, useRef, useState, type ReactNode } from 'react'

const sections = [
  ['knowledge', 'Knowledge', 'Workspace', 'M3 4h7l2 2 2-2h7v14h-7l-2 2-2-2H3z M12 6v14'],
  ['tools', 'Tools', 'Workspace', 'M5 6h14 M5 12h14 M5 18h14 M8 3v6 M16 9v6 M10 15v6'],
  ['approvals', 'Approvals', 'Workspace', 'M5 4h14v16H5z M8 12l3 3 5-6'],
  ['shopify', 'Shopify', 'Workspace', 'M5 8h14l1 12H4z M9 8V6a3 3 0 0 1 6 0v2'],
  ['refund-policy', 'Refund policy', 'Governance', 'M6 3h9l3 3v15H6z M9 11h6 M9 15h6'],
  ['administration', 'Administration', 'Governance', 'M8 12a3 3 0 1 0 0-6 3 3 0 0 0 0 6 M2 20v-2a6 6 0 0 1 12 0v2 M16 6a3 3 0 0 1 0 6 M17 15a5 5 0 0 1 5 5'],
  ['models', 'Models', 'Monitoring', 'M3 18h18 M6 15v-4 M12 15V4 M18 15V8'],
  ['traces', 'Traces', 'Monitoring', 'M2 12h5l3-7 4 14 3-7h5'],
  ['evaluations', 'Evaluations', 'Monitoring', 'M4 5h16v14H4z M7 13l3-3 3 2 4-5'],
  ['session', 'Current session', 'Account', 'M4 5h16v14H4z M8 10h3 M8 14h7'],
] as const
type Section = typeof sections[number][0]
type Panels = Record<Section, ReactNode>

// Keep visited forms mounted so switching sections preserves input and pending requests.
function SectionView({ active, children }: { active: boolean; children: ReactNode }) {
  const [visited, setVisited] = useState(active)
  useEffect(() => { if (active) setVisited(true) }, [active])
  return active || visited ? <div className="section-view" hidden={!active}>{children}</div> : null
}

export function WorkspaceSections({ panels }: { panels: Panels }) {
  const [hash, setHash] = useState(() => window.location.hash.slice(1))
  const available = sections.filter(([id]) => panels[id])
  const selected = available.find(([id]) => id === hash) ?? sections[0]
  const currentLink = useRef<HTMLAnchorElement>(null)
  const content = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const update = () => setHash(window.location.hash.slice(1))
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  useEffect(() => {
    if (!hash) return
    currentLink.current?.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' })
    content.current?.focus({ preventScroll: true })
    window.scrollTo({ top: 0, behavior: 'instant' })
  }, [hash])

  return <div className="work-layout">
    <nav className="work-nav" aria-label="Workspace sections">
      {Array.from(new Set(available.map(([, , group]) => group))).map(group =>
        <div key={group} className="work-group">
          <span className="work-group-label">{group}</span>
          {available.filter(([, , category]) => category === group).map(([id, label, , icon]) =>
            <a key={id} href={'#' + id} aria-current={selected[0] === id ? 'page' : undefined}
              ref={selected[0] === id ? currentLink : undefined}>
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d={icon} /></svg>{label}
            </a>)}
        </div>)}
    </nav>
    <div className="work-content" tabIndex={-1} ref={content} aria-label={selected[1]} role="region">
      {available.map(([id]) => <SectionView key={id} active={id === selected[0]}>{panels[id]}</SectionView>)}
    </div>
  </div>
}
