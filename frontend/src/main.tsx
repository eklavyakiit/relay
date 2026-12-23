import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Activity, ArrowDownRight, ArrowRight, ArrowUpRight, Boxes, ChevronRight, CircleHelp, Clock3, Code2, GitBranch, LayoutGrid, List, Menu, PanelLeftClose, PanelLeftOpen, Play, Plus, Search, Settings2, Sparkles, Workflow as WorkflowIcon, X, Zap } from 'lucide-react';
import '@xyflow/react/dist/style.css';
import './style.css';
import { api, format, stamp, terminal } from './api';
import type { Credential, Run, RunEvent, Saved, Server, Tool, Workflow } from './api';
import { blank, Editor } from './editor';
import { templateMeta } from './meta';

const sections = [
  { title: 'Overview', icon: LayoutGrid }, { title: 'Workflows', icon: WorkflowIcon },
  { title: 'Executions', icon: Activity }, { title: 'Templates', icon: Boxes },
  { title: 'Tools & MCP', icon: Code2 }, { title: 'Settings', icon: Settings2 },
] as const;
type Section = typeof sections[number]['title'];
const examples = ['Analyze internship emails', 'Summarize GitHub issues', 'Create a daily briefing'];

function App() {
  const [section, setSection] = useState<Section>('Overview');
  const [collapsed, setCollapsed] = useState(false);
  const [workflows, setWorkflows] = useState<Saved[]>([]);
  const [templates, setTemplates] = useState<Workflow[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [draft, setDraft] = useState<Workflow | Saved>();
  const [draftKey, setDraftKey] = useState(0);
  const [prompt, setPrompt] = useState('');
  const [demo, setDemo] = useState(true);
  const [planning, setPlanning] = useState(false);
  const [notice, setNotice] = useState('');
  const [needsAuth, setNeedsAuth] = useState(false);
  const [token, setToken] = useState('');
  const [tracking, setTracking] = useState('');
  const [drawer, setDrawer] = useState(false);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [current, setCurrent] = useState<Run>();
  const [filter, setFilter] = useState('');
  const [loaded, setLoaded] = useState(false);

  const fail = useCallback((message: string) => setNotice(message), []);
  const reload = useCallback(async () => {
    try {
      const [items, library, history] = await Promise.all([
        api<Saved[]>('/workflows'), api<Workflow[]>('/templates'), api<Run[]>('/runs'),
      ]);
      setWorkflows(items); setTemplates(library); setRuns(history); setLoaded(true);
    } catch (error) { fail((error as Error).message); }
  }, [fail]);
  useEffect(() => {
    const needed = () => setNeedsAuth(true);
    window.addEventListener('relay-auth', needed);
    void reload();
    return () => window.removeEventListener('relay-auth', needed);
  }, [reload]);
  useEffect(() => {
    if (!tracking) return;
    let open = true;
    let socket: WebSocket | undefined;
    let timer: number | undefined;
    let cursor = 0;
    const ingest = (event: RunEvent) => {
      if (!open || event.id <= cursor) return;
      cursor = event.id;
      setEvents(previous => [...previous, event]);
      if (!event.node_id && terminal.includes(event.status)) {
        api<Run>('/runs/' + tracking).then(run => { if (open) setCurrent(run); }).catch(() => {});
        void reload();
      }
    };
    const refresh = async () => {
      try {
        const updates = await api<RunEvent[]>(`/runs/${tracking}/events?after=${cursor}`);
        updates.forEach(ingest);
        const run = await api<Run>('/runs/' + tracking);
        if (open) setCurrent(run);
        if (open && (!terminal.includes(run.status) || updates.length === 500)) timer = window.setTimeout(refresh, 1000);
      } catch (error) { if (open) fail((error as Error).message); }
    };
    api<Run>('/runs/' + tracking).then(run => { if (open) setCurrent(run); }).catch(e => { if (open) fail(e.message); });
    const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
    socket = new WebSocket(`${scheme}//${location.host}/api/runs/${tracking}/stream`);
    socket.onmessage = event => ingest(JSON.parse(event.data) as RunEvent);
    socket.onclose = () => { if (open) void refresh(); };
    return () => { open = false; socket?.close(); window.clearTimeout(timer); };
  }, [tracking, fail, reload]);

  function navigate(next: Section) {
    setSection(next); setDraft(undefined); setFilter(''); setDrawer(false);
    if (next === 'Executions' || next === 'Overview') void reload();
  }
  function openEditor(workflow: Workflow | Saved) {
    setDraft(workflow); setDraftKey(key => key + 1); setTracking(''); setEvents([]); setDrawer(false); setNotice('');
  }
  function watch(id: string) {
    if (id !== tracking) { setEvents([]); setCurrent(undefined); setTracking(id); }
    setDrawer(true);
  }
  async function start(id: string, data: unknown = null) {
    try { watch((await api<{ id: string }>(`/workflows/${id}/runs`, 'POST', { data })).id); }
    catch (error) { fail((error as Error).message); }
  }
  async function generate(event: React.FormEvent) {
    event.preventDefault();
    if (prompt.trim().length < 3) return;
    setPlanning(true);
    try { openEditor(await api<Workflow>('/workflows/generate', 'POST', { prompt: prompt.trim(), demo })); }
    catch (error) { fail((error as Error).message); }
    finally { setPlanning(false); }
  }
  const pending = useMemo(() => {
    const last = new Map<string, RunEvent>();
    events.forEach(event => { if (event.node_id) last.set(event.node_id, event); });
    return [...last.values()].filter(event => event.status === 'awaiting_approval');
  }, [events]);
  const visibleWorkflows = workflows.filter(item => [item.name, item.description].some(value => value.toLowerCase().includes(filter.toLowerCase())));
  const currentDone = current && terminal.includes(current.status);

  return <div className={`shell ${collapsed ? 'collapsed' : ''}`}>
    <aside className="sidebar">
      <button className="brand" onClick={() => navigate('Overview')} title="Relay overview"><span className="brand-icon"><Zap size={20} fill="currentColor" /></span><span>Relay</span></button>
      <div className="workspace"><div className="workspace-icon">R</div><div><strong>Relay workspace</strong><small>Local workspace</small></div></div>
      <nav aria-label="Main navigation">
        <span className="nav-label">Workspace</span>
        {sections.map(({ title, icon: Icon }) => <button key={title} title={title} onClick={() => navigate(title)}
          className={(draft ? title === 'Workflows' : title === section) ? 'nav-active' : ''}>
          <Icon size={17} /><span>{title}</span></button>)}
      </nav>
      <div className="sidebar-bottom">
        <a className="nav-link" title="API documentation" href="/docs" target="_blank" rel="noreferrer"><CircleHelp size={17} /><span>API documentation</span><ArrowUpRight className="external" size={13} /></a>
        <button className="nav-link" onClick={() => setCollapsed(!collapsed)} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
          {collapsed ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}<span>Collapse sidebar</span></button>
      </div>
    </aside>
    <main className="main">
      <header className="topbar"><div className="crumb"><button className="icon-btn mobile-menu" aria-label="Toggle navigation" onClick={() => setCollapsed(!collapsed)}><Menu size={17} /></button>
        <span>Workspace</span><ChevronRight size={14} /><strong>{draft ? 'Workflow editor' : section}</strong></div>
        <div className="top-actions"><span className="local-status"><i /> {loaded ? 'Local instance' : 'Connecting'}</span>
          <button className="btn new-workflow" onClick={() => openEditor(blank())}><Plus size={15} /> New workflow</button></div>
      </header>
      {draft ? <Editor key={draftKey} initial={draft} close={() => navigate('Workflows')} events={events}
        saved={item => setWorkflows(previous => [item, ...previous.filter(workflow => workflow.id !== item.id)])}
        run={start} fail={fail} /> :
      <div className="content">
        {section === 'Overview' && <>
          <div className="page-heading"><div><h1>Overview</h1><p>Build, run, and monitor your automations.</p></div><button className="btn" onClick={() => navigate('Executions')}><Activity size={16} /> View executions</button></div>
          <form className="generator" onSubmit={generate}>
            <div className="generator-title"><span className="tile tone-green"><Sparkles size={20} /></span><div><h2>Create with AI</h2><p>Describe what you want to automate.</p></div></div>
            <div className="composer"><textarea aria-label="Workflow instruction" value={prompt} onChange={e => setPrompt(e.target.value)} placeholder="Every morning, check my unread emails for internship opportunities…" />
              <div className="composer-bar"><label className="inline-check"><input type="checkbox" checked={demo} onChange={e => setDemo(e.target.checked)} /> Demo mode</label>
                <button className="btn primary" disabled={planning || prompt.trim().length < 3}><Sparkles size={16} />{planning ? 'Generating…' : 'Generate workflow'}<ArrowRight size={16} /></button></div></div>
            <div className="examples">{examples.map(example => <button type="button" key={example} onClick={() => setPrompt(example)}>{example}<ArrowDownRight size={13} /></button>)}</div>
          </form>
          <div className="metrics">
            <Metric label="Workflows" value={workflows.length} icon={WorkflowIcon} />
            <Metric label="Recent executions" value={runs.length} icon={Activity} />
            <Metric label="Success rate" value={runs.filter(run => terminal.includes(run.status)).length ?
              Math.round(100 * runs.filter(run => run.status === 'succeeded').length / runs.filter(run => terminal.includes(run.status)).length) + '%' : '—'} icon={GitBranch} />
          </div>
          <div className="section-head"><div><h2>Start from a template</h2><p>Try a workflow with sample data.</p></div><button className="text-btn" onClick={() => navigate('Templates')}>All templates <ArrowRight size={15} /></button></div>
          <Library templates={templates.slice(0, 3)} onOpen={openEditor} />
          <div className="section-head lower"><div><h2>Recent executions</h2><p>Inspect workflow results and logs.</p></div><button className="text-btn" onClick={() => navigate('Executions')}>View all <ArrowRight size={15} /></button></div>
          <RunTable runs={runs.slice(0, 5)} onOpen={watch} />
        </>}
        {section === 'Workflows' && <>
          <div className="page-heading"><div><h1>Workflows</h1><p>Open an automation to edit, schedule, or run it.</p></div>
            <button className="btn primary" onClick={() => openEditor(blank())}><Plus size={16} /> New workflow</button></div>
          <div className="search"><Search size={17} /><input aria-label="Search workflows" placeholder="Search workflows" value={filter} onChange={e => setFilter(e.target.value)} /></div>
          <div className="table">{visibleWorkflows.length ? visibleWorkflows.map(workflow => <div className="workflow-row" key={workflow.id}>
            <button className="row-title" onClick={() => openEditor(workflow)}><span className="tile tone-green"><WorkflowIcon size={18} /></span>
              <span><strong>{workflow.name}</strong><small>{workflow.description || `${workflow.nodes.length} nodes`}</small></span></button>
            <span className="tag">{workflow.demo ? 'Demo' : 'Live'}</span><span className="muted">{stamp(workflow.updated)}</span>
            <button className="icon-btn" aria-label={`Run ${workflow.name}`} onClick={() => start(workflow.id)}><Play size={16} /></button>
          </div>) : <Empty title={filter ? 'No matching workflows' : 'No saved workflows'} text={filter ? 'Try a different search.' : 'Create a workflow or start from a template.'} />}</div>
        </>}
        {section === 'Templates' && <>
          <div className="page-heading"><div><h1>Templates</h1><p>Five executable examples that work with demo data.</p></div></div>
          <Library templates={templates} onOpen={openEditor} />
        </>}
        {section === 'Executions' && <>
          <div className="page-heading"><div><h1>Executions</h1><p>Review live and completed workflow runs.</p></div><button className="btn" onClick={reload}>Refresh</button></div>
          <RunTable runs={runs} onOpen={watch} />
        </>}
        {section === 'Tools & MCP' && <ToolsPage fail={fail} />}
        {section === 'Settings' && <SettingsPage fail={fail} />}
      </div>}
    </main>
    {drawer && <aside className="run-drawer" aria-label="Execution details">
      <div className="section-head"><div><h2>Execution details</h2><p>{current?.name ?? 'Loading run…'}</p></div>
        <button className="icon-btn" aria-label="Close execution details" onClick={() => setDrawer(false)}><X size={19} /></button></div>
      {current && <div className="run-toolbar"><Status status={current.status} />{current.demo && <span className="tag">Demo</span>}
        {!currentDone && <button className="btn danger" onClick={() => api('/runs/' + tracking + '/cancel', 'POST').catch(e => fail(e.message))}>Cancel run</button>}</div>}
      {!currentDone && pending.map(event => <div className="approval" key={event.id}>
        <strong>Approval required</strong><small>{event.detail?.label ?? event.node_id}</small>
        {event.detail?.actions?.map(action => <small key={action.label + action.tool}>{action.label} · <code>{action.tool}</code></small>)}
        <p>Review the workflow configuration before allowing this action to proceed.</p>
        <div className="run-toolbar">{[true, false].map(approved => <button key={String(approved)} className={`btn ${approved ? 'primary' : ''}`}
          onClick={() => api(`/runs/${tracking}/approvals/${event.node_id}`, 'POST', { approved }).catch(e => fail(e.message))}>
          {approved ? 'Approve' : 'Reject'}</button>)}</div>
      </div>)}
      <h3>Live logs</h3>
      <div className="event-list" aria-live="polite">{events.length ? events.map(event => <div className="event" key={event.id}>
        <time>{new Date(event.time).toLocaleTimeString()}</time><span>{event.node_id || 'Run'}</span><Status status={event.status} />
        {event.detail?.message && <small>{event.detail.message}</small>}</div>) : <p className="muted">Waiting for events…</p>}</div>
      {current?.result != null && <><h3>Output</h3><pre>{format(current.result)}</pre></>}
    </aside>}
    {notice && !needsAuth && <div className="toast" role="alert"><span>{notice}</span><button className="icon-btn" aria-label="Dismiss message" onClick={() => setNotice('')}><X size={17} /></button></div>}
    {needsAuth && <div className="modal-backdrop"><form className="modal" onSubmit={async event => {
      event.preventDefault();
      try { await api('/session', 'POST', { value: token }); setToken(''); setNeedsAuth(false); setNotice(''); await reload(); }
      catch (error) { fail((error as Error).message); }
    }}><h2>Sign in to Relay</h2><label>Workspace access token<input type="password" value={token} onChange={event => setToken(event.target.value)} required /></label>
      {notice && <p className="error-text" role="alert">{notice}</p>}<button className="btn primary">Sign in</button></form></div>}
  </div>;
}

function Metric({ label, value, icon: Icon }: { label: string; value: number | string; icon: typeof Activity }) {
  return <div className="metric"><div><span>{label}</span><strong>{value}</strong></div><span className="tile tone-gray"><Icon size={17} /></span></div>;
}

function Library({ templates, onOpen }: { templates: Workflow[]; onOpen: (workflow: Workflow) => void }) {
  return <div className="template-grid">{templates.map((workflow, i) => {
    const { icon: Icon, tone, type } = templateMeta[i] ?? templateMeta[0];
    return <button className="template-card" key={workflow.name} onClick={() => onOpen(workflow)}>
      <div className="template-top"><span className={`tile tone-${tone}`}><Icon size={19} /></span><ArrowUpRight size={17} /></div>
      <strong>{workflow.name}</strong><p>{workflow.description}</p>
      <div className="template-foot"><span>{type}</span><span><GitBranch size={13} /> {workflow.nodes.length} nodes</span></div>
    </button>;
  })}</div>;
}

function Empty({ title, text }: { title: string; text: string }) {
  return <div className="empty"><span className="tile tone-gray"><List size={19} /></span><strong>{title}</strong><p>{text}</p></div>;
}
function Status({ status }: { status: string }) {
  return <span className={`status status-${status}`}><i />{status.replaceAll('_', ' ')}</span>;
}
function RunTable({ runs, onOpen }: { runs: Run[]; onOpen: (id: string) => void }) {
  return <div className="table">{runs.length ? <><div className="run-row table-head"><span>Workflow</span><span>Status</span><span>Started</span><span /></div>
    {runs.map(run => <button className="run-row" key={run.id} onClick={() => onOpen(run.id)}>
      <span><strong>{run.name}</strong>{run.demo && <small>Demo</small>}</span><Status status={run.status} /><span className="muted"><Clock3 size={13} /> {stamp(run.created)}</span><ChevronRight size={16} /></button>)}
    </> : <Empty title="No executions yet" text="Run a workflow to see its events and output here." />}</div>;
}

function ToolsPage({ fail }: { fail: (message: string) => void }) {
  const [tools, setTools] = useState<Tool[]>([]);
  const [servers, setServers] = useState<Server[]>([]);
  const [discovered, setDiscovered] = useState<Record<string, Tool[]>>({});
  const [loading, setLoading] = useState('');
  const fetchServers = useCallback(() => api<Server[]>('/mcp').then(setServers), []);
  useEffect(() => {
    api<Tool[]>('/tools').then(setTools).catch(e => fail(e.message));
    fetchServers().catch(e => fail(e.message));
  }, [fail, fetchServers]);
  return <>
    <div className="page-heading"><div><h1>Tools & MCP</h1><p>Inspect available actions and manage configured MCP servers.</p></div></div>
    <h2>Built-in tools</h2>
    <div className="table tools-table">{tools.map(tool => <ToolRow key={tool.name} tool={tool} />)}</div>
    <div className="section-head lower"><div><h2>MCP servers</h2><p>Add trusted stdio servers with <code>RELAY_MCP_SERVERS</code>.</p></div></div>
    <div className="table">{servers.map(server => <div key={server.name} className="server">
      <div className="section-head"><div><strong>{server.name}</strong><small className="muted">{server.local_demo ? 'Local demonstration server' : 'Configured stdio server'}</small></div>
        <div className="top-actions"><button className="btn" disabled={!server.enabled || loading === server.name} onClick={async () => {
          setLoading(server.name);
          try {
            const items = await api<Tool[]>(`/mcp/${server.name}/tools`);
            setDiscovered(previous => ({ ...previous, [server.name]: items }));
          } catch (error) { fail((error as Error).message); } finally { setLoading(''); }
        }}>{loading === server.name ? 'Discovering…' : 'Discover tools'}</button>
        <button className="btn" onClick={() => api('/mcp/' + server.name, 'PUT', { enabled: !server.enabled }).then(fetchServers).catch(e => fail(e.message))}>{server.enabled ? 'Disable' : 'Enable'}</button></div>
      </div>{server.enabled && discovered[server.name]?.map(tool => <ToolRow key={tool.name} tool={tool} />)}
    </div>)}</div>
  </>;
}

function ToolRow({ tool }: { tool: Tool }) {
  return <details className="tool-row"><summary><code>{tool.name}</code><span>{tool.description}</span>{tool.approval && <span className="tag">Approval required</span>}</summary>
    <pre>{format({ input: tool.input, output: tool.output })}</pre></details>;
}

function SettingsPage({ fail }: { fail: (message: string) => void }) {
  const [items, setItems] = useState<Credential[]>([]);
  const [values, setValues] = useState<Record<string, string>>({});
  const [updated, setUpdated] = useState('');
  const refresh = useCallback(() => api<Credential[]>('/settings').then(setItems), []);
  useEffect(() => { refresh().catch(e => fail(e.message)); }, [refresh, fail]);
  async function save(key: string, value: string) {
    try {
      await api('/settings/' + key, 'PUT', { value });
      setValues(previous => ({ ...previous, [key]: '' }));
      setUpdated(key);
      await refresh();
    } catch (error) { fail((error as Error).message); }
  }
  return <>
    <div className="page-heading"><div><h1>Settings</h1><p>Configure the credentials used by live workflows.</p></div></div>
    <div className="table">{items.map(item => <form key={item.key} className="credential" onSubmit={event => {
      event.preventDefault(); void save(item.key, values[item.key] ?? '');
    }}><label>{item.key}<input value={values[item.key] ?? ''} type={item.model ? 'text' : 'password'}
      placeholder={item.model ?? (item.configured ? 'Configured' : 'Enter value')} autoComplete="off"
      onChange={event => setValues({ ...values, [item.key]: event.target.value })} /></label>
      <button className="btn" disabled={!values[item.key]}>Save</button>
      {item.configured && <button className="btn" type="button" onClick={() => save(item.key, '')}>Reset</button>}
      {updated === item.key && <span className="success-text" role="status">Updated</span>}</form>)}</div>
  </>;
}

createRoot(document.getElementById('root')!).render(<App />);
