import { useCallback, useEffect, useMemo, useState } from 'react';
import { Background, Controls, Handle, MiniMap, Position, ReactFlow, ReactFlowProvider, applyEdgeChanges, applyNodeChanges, useReactFlow } from '@xyflow/react';
import type { Connection, Edge, Node, NodeProps } from '@xyflow/react';
import { ArrowLeft, Check, ChevronDown, LayoutGrid, Play, Plus, Save, Trash2, X } from 'lucide-react';
import { api, format } from './api';
import type { Kind, Link, RunEvent, Saved, Step, Workflow } from './api';
import { defaults, kinds } from './meta';

type FlowNode = Node<{ step: Step; status?: string }, 'relay'>;
const trigger = (kind: Kind) => ['manual', 'schedule', 'webhook'].includes(kind);

function CanvasNode({ data, selected }: NodeProps<FlowNode>) {
  const { step, status } = data;
  const meta = kinds[step.kind];
  const Icon = meta.icon;
  return <div className={`canvas-node ${selected ? 'selected' : ''} ${status ?? ''}`}>
    {!trigger(step.kind) && <Handle type="target" position={Position.Left} />}
    <div className={`node-icon tone-${meta.tone}`}><Icon size={17} /></div>
    <div><strong>{step.label}</strong><small>{status?.replaceAll('_', ' ') || meta.title}</small></div>
    {step.kind === 'branch' ?
      <><Handle type="source" id="true" position={Position.Right} style={{ top: '35%', background: '#a3e635' }} />
        <Handle type="source" id="false" position={Position.Right} style={{ top: '70%', background: '#fb7185' }} /></>
      : <Handle type="source" position={Position.Right} />}
  </div>;
}

const nodeTypes = { relay: CanvasNode };
const edgeId = (edge: Link) => `${edge.source}|${edge.target}|${edge.when ?? ''}`;

export function blank(): Workflow {
  return { name: 'Untitled workflow', description: '', demo: true, nodes: [
    { id: 'trigger', kind: 'manual', label: 'Manual trigger', config: {}, x: 40, y: 100, retries: 0, timeout: 30 },
    { id: 'output', kind: 'output', label: 'Output', config: {}, x: 310, y: 100, retries: 0, timeout: 30 },
  ], edges: [{ source: 'trigger', target: 'output' }] };
}

type Props = { initial: Workflow | Saved; events: RunEvent[]; close: () => void; saved: (item: Saved) => void;
  run: (id: string, data: unknown) => void; fail: (message: string) => void };

export function Editor(props: Props) {
  return <ReactFlowProvider><EditorCanvas {...props} /></ReactFlowProvider>;
}

function EditorCanvas({ initial, events, close, saved, run, fail }: Props) {
  const [workflow, setWorkflow] = useState<Workflow>(() => ({
    name: initial.name, description: initial.description, demo: initial.demo,
    nodes: initial.nodes.map(step => ({ ...step, retries: step.retries ?? 0, timeout: step.timeout ?? 30, config: step.config ?? {} })),
    edges: initial.edges,
  }));
  const [id, setId] = useState('id' in initial ? initial.id : '');
  const [selected, setSelected] = useState('');
  const [menu, setMenu] = useState(false);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [config, setConfig] = useState('');
  const [configError, setConfigError] = useState(false);
  const [runInput, setRunInput] = useState('');
  const [toolOptions, setToolOptions] = useState<string[]>([]);
  const [measurements, setMeasurements] = useState<Record<string, { width: number; height: number }>>({});
  const flow = useReactFlow();
  const active = workflow.nodes.find(node => node.id === selected);

  useEffect(() => {
    api<{ name: string }[]>('/tools').then(items => setToolOptions(items.map(item => item.name))).catch(() => {});
  }, []);

  const nodeStatuses = useMemo(() => new Map(events.map(event => [event.node_id, event.status])), [events]);
  const nodes = useMemo<FlowNode[]>(() => workflow.nodes.map(step => ({
    id: step.id, type: 'relay', position: { x: step.x, y: step.y }, selected: step.id === selected,
    measured: measurements[step.id],
    data: { step, status: nodeStatuses.get(step.id) },
  })), [workflow.nodes, selected, nodeStatuses, measurements]);
  const edges = useMemo<Edge[]>(() => workflow.edges.map(edge => ({
    id: edgeId(edge), source: edge.source, target: edge.target, sourceHandle: edge.when,
    label: edge.when, style: { stroke: '#737783', strokeWidth: 1.6 }, labelStyle: { fill: '#e5e7eb' },
    labelBgStyle: { fill: '#25272c' },
  })), [workflow.edges]);

  function selectNode(node?: Step) {
    setSelected(node?.id ?? '');
    setConfig(node ? format(node.config) : '');
    setConfigError(false);
  }

  function editNode(patch: Partial<Step>) {
    setWorkflow(current => ({ ...current, nodes: current.nodes.map(node => node.id === selected ? { ...node, ...patch } : node),
      edges: typeof patch.kind === 'string' && patch.kind !== active?.kind ? current.edges.map(edge =>
        edge.source === selected ? { ...edge, when: patch.kind === 'branch' ? 'true' : null } : edge) : current.edges }));
  }

  function add(kind: Kind, position?: { x: number; y: number }) {
    if (configError) { fail('Fix the selected node configuration first.'); return; }
    const point = position ?? flow.screenToFlowPosition({ x: window.innerWidth / 2, y: window.innerHeight / 2 });
    const step = { id: crypto.randomUUID(), kind, label: kinds[kind].title, config: defaults[kind] ?? {},
      ...point, retries: 0, timeout: kind === 'approval' ? 300 : 30 };
    setWorkflow(current => ({ ...current, nodes: [...current.nodes, step] }));
    selectNode(step);
    setMenu(false);
  }

  function remove(id: string) {
    setWorkflow(current => ({ ...current, nodes: current.nodes.filter(node => node.id !== id),
      edges: current.edges.filter(edge => edge.source !== id && edge.target !== id) }));
    selectNode();
  }

  const connect = useCallback((connection: Connection) => {
    const link: Link = { source: connection.source, target: connection.target,
      when: connection.sourceHandle === 'true' || connection.sourceHandle === 'false' ? connection.sourceHandle : null };
    if (link.source === link.target) return;
    setWorkflow(current => current.edges.some(edge => edgeId(edge) === edgeId(link)) ? current :
      { ...current, edges: [...current.edges, link] });
  }, []);

  function layout() {
    const levels = new Map<string, number>();
    for (let pass = 0; pass < workflow.nodes.length; pass++) {
      for (const edge of workflow.edges) {
        const level = Math.min(workflow.nodes.length, (levels.get(edge.source) ?? 0) + 1);
        levels.set(edge.target, Math.max(level, levels.get(edge.target) ?? 0));
      }
    }
    const rows = new Map<number, number>();
    setWorkflow(current => ({ ...current, nodes: current.nodes.map(node => {
      const level = levels.get(node.id) ?? 0;
      const row = rows.get(level) ?? 0;
      rows.set(level, row + 1);
      return { ...node, x: level * 255, y: row * 110 };
    }) }));
    window.setTimeout(() => flow.fitView({ padding: 0.25, duration: 250 }), 50);
  }

  async function action(type: 'validate' | 'save' | 'run') {
    setBusy(true);
    setMessage('');
    try {
      if (configError) throw new Error('Fix the selected node configuration first.');
      if (type === 'validate') {
        await api('/workflows/validate', 'POST', workflow);
        setMessage('Workflow is valid');
      } else {
        const data = type === 'run' && runInput.trim() ? JSON.parse(runInput) : null;
        const item = await api<Saved>(id ? '/workflows/' + id : '/workflows', id ? 'PUT' : 'POST', workflow);
        setId(item.id);
        saved(item);
        if (type === 'run') run(item.id, data);
        else setMessage('Saved');
      }
    } catch (error) { fail((error as Error).message); }
    finally { setBusy(false); }
  }

  return <section className="editor">
    <div className="editor-bar">
      <button className="icon-btn" aria-label="Back to workflows" onClick={close}><ArrowLeft size={18} /></button>
      <input className="workflow-name" aria-label="Workflow name" value={workflow.name} onChange={e => setWorkflow({ ...workflow, name: e.target.value })} />
      <label className="inline-check"><input type="checkbox" checked={workflow.demo} onChange={e => setWorkflow({ ...workflow, demo: e.target.checked })} /> Demo</label>
      <div className="spacer" />
      {message && <span className="success-text" role="status">{message}</span>}
      <button className="btn" onClick={layout}><LayoutGrid size={15} /> Layout</button>
      <button className="btn" disabled={busy} onClick={() => action('validate')}><Check size={15} /> Validate</button>
      <button className="btn" disabled={busy} onClick={() => action('save')}><Save size={15} /> Save</button>
      <button className="btn primary" disabled={busy} onClick={() => action('run')}><Play size={15} /> Run</button>
    </div>
    <div className="editor-body">
      <div className="flow-wrap" onDragOver={e => { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; }}
        onDrop={e => {
          e.preventDefault();
          const kind = e.dataTransfer.getData('application/relay-kind') as Kind;
          if (Object.hasOwn(kinds, kind)) add(kind, flow.screenToFlowPosition({ x: e.clientX, y: e.clientY }));
        }}>
        <div className="palette">
          <button className="btn" onClick={() => setMenu(!menu)}><Plus size={16} /> Add node <ChevronDown size={13} /></button>
          {menu && <div className="palette-list">{Object.entries(kinds).map(([kind, meta]) => {
            const Icon = meta.icon;
            return <button draggable onDragStart={e => e.dataTransfer.setData('application/relay-kind', kind)}
              onClick={() => add(kind as Kind)} key={kind}><Icon size={16} /> {meta.title}</button>;
          })}</div>}
        </div>
        <ReactFlow<FlowNode> nodes={nodes} edges={edges} nodeTypes={nodeTypes} colorMode="dark" fitView fitViewOptions={{ padding: 0.3, maxZoom: 1.1 }}
          onConnect={connect} onNodeClick={(_, node) => { if (!configError) selectNode(node.data.step); }}
          onPaneClick={() => { if (!configError) selectNode(); }} deleteKeyCode={null}
          onNodesChange={changes => {
            const resized = changes.flatMap(change => change.type === 'dimensions' && change.dimensions ?
              [[change.id, change.dimensions] as const] : []);
            if (resized.length) setMeasurements(current => ({ ...current, ...Object.fromEntries(resized) }));
            const positions = new Map(applyNodeChanges(changes.filter(change => change.type === 'position'), nodes)
              .map(node => [node.id, node.position]));
            if (changes.some(change => change.type === 'position')) setWorkflow(current => ({
              ...current, nodes: current.nodes.map(node => ({ ...node, ...positions.get(node.id) })),
            }));
          }}
          onEdgesChange={changes => {
            const kept = new Set(applyEdgeChanges(changes, edges).map(edge => edge.id));
            if (changes.some(change => change.type === 'remove')) setWorkflow(current => ({
              ...current, edges: current.edges.filter(edge => kept.has(edgeId(edge))),
            }));
          }} onEdgeDoubleClick={(_, edge) => setWorkflow(current => ({
            ...current, edges: current.edges.filter(link => edgeId(link) !== edge.id),
          }))}>
          <Background gap={22} size={1} color="#36383e" /><Controls /><MiniMap pannable zoomable nodeColor="#829371" maskColor="#11121470" />
        </ReactFlow>
      </div>
      <aside className="inspector">
        {active ? <>
          <div className="section-head"><h3>Node configuration</h3><button className="icon-btn" aria-label="Close configuration" onClick={() => { if (!configError) selectNode(); }}><X size={17} /></button></div>
          <label>Label<input value={active.label} onChange={e => editNode({ label: e.target.value })} /></label>
          <label>Type<select value={active.kind} onChange={e => {
            const kind = e.target.value as Kind;
            const next = defaults[kind] ?? {};
            editNode({ kind, config: next, timeout: kind === 'approval' ? 300 : active.timeout });
            setConfig(format(next)); setConfigError(false);
          }}>{Object.entries(kinds).map(([key, item]) => <option key={key} value={key}>{item.title}</option>)}</select></label>
          <div className="two"><label>Retries<input type="number" min={0} max={3} value={active.retries} onChange={e => editNode({ retries: Number(e.target.value) })} /></label>
            <label>Timeout (s)<input type="number" min={1} max={300} value={active.timeout} onChange={e => editNode({ timeout: Number(e.target.value) })} /></label></div>
          {active.kind === 'tool' && <label>Built-in tool<select value={String(active.config.tool ?? '')} onChange={e => {
            if (!e.target.value) return;
            const next = { ...active.config, tool: e.target.value, args: {} };
            editNode({ config: next }); setConfig(format(next)); setConfigError(false);
          }}><option value="">Custom / MCP</option>{toolOptions.map(tool => <option key={tool}>{tool}</option>)}</select></label>}
          <label>Configuration JSON<textarea spellCheck={false} value={config} rows={8} aria-invalid={configError} onChange={e => {
            setConfig(e.target.value);
            try {
              const parsed = JSON.parse(e.target.value);
              if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') throw new Error();
              editNode({ config: parsed }); setConfigError(false);
            } catch { setConfigError(true); }
          }} /></label>
          {configError && <span className="error-text">Enter a valid JSON object.</span>}
          <small className="muted">Node ID <code>{active.id}</code></small>
          {active.kind === 'branch' && <p className="muted">Connect the green handle for true and the pink handle for false.</p>}
          <button className="btn danger" onClick={() => remove(active.id)}><Trash2 size={15} /> Remove node</button>
        </> : <>
          <h3>Workflow details</h3>
          <label>Description<textarea rows={4} value={workflow.description} onChange={e => setWorkflow({ ...workflow, description: e.target.value })} /></label>
          <label>Manual run input<textarea rows={3} placeholder="Optional JSON" spellCheck={false} value={runInput} onChange={e => setRunInput(e.target.value)} /></label>
          <p className="muted">Select a node to configure it. Double-click a connection to remove it.</p>
          {id && <Scheduling workflowId={id} workflow={workflow} fail={fail} />}
        </>}
      </aside>
    </div>
  </section>;
}

function Scheduling({ workflowId, workflow, fail }: { workflowId: string; workflow: Workflow; fail: Props['fail'] }) {
  type Schedule = { id: string; next_at: string; kind: string; active: boolean };
  const [items, setItems] = useState<Schedule[]>([]);
  const [kind, setKind] = useState('interval');
  const [seconds, setSeconds] = useState(3600);
  const [at, setAt] = useState('');
  const [hook, setHook] = useState<{ path: string }>();
  const path = '/workflows/' + workflowId + '/schedules';
  const reload = useCallback(() => api<Schedule[]>(path).then(setItems), [path]);
  const scheduled = workflow.nodes.some(node => node.kind === 'schedule');
  useEffect(() => { if (scheduled) reload().catch(e => fail(e.message)); }, [scheduled, reload, fail]);
  if (workflow.nodes.some(node => node.kind === 'webhook')) return <div className="subsection">
    <h3>Webhook</h3>
    <button className="btn" onClick={() => api<{ path: string }>('/workflows/' + workflowId + '/webhook').then(setHook).catch(e => fail(e.message))}>Show webhook details</button>
    {hook && <><p className="muted">POST JSON with a <code>data</code> property. Retrieve the dedicated Bearer token on the Relay host.</p>
      <label>Path<input readOnly value={hook.path} /></label><label>Token command<input readOnly value={`uv run python -m relay.webhook_token ${workflowId}`} /></label></>}
  </div>;
  if (!scheduled) return null;
  return <div className="subsection">
    <h3>Schedules</h3>
    <label>Type<select value={kind} onChange={e => setKind(e.target.value)}><option value="interval">Recurring</option><option value="once">One time</option></select></label>
    {kind === 'interval' ? <label>Interval (seconds)<input min={10} value={seconds} type="number" onChange={e => setSeconds(Number(e.target.value))} /></label> :
      <label>Local date and time<input type="datetime-local" value={at} onChange={e => setAt(e.target.value)} /></label>}
    <button className="btn" onClick={async () => {
      try {
        await api(path, 'POST', kind === 'interval' ? { kind, seconds } : { kind, at: new Date(at).toISOString() });
        await reload();
      } catch (e) { fail((e as Error).message); }
    }}>Add schedule</button>
    {items.filter(item => item.active).map(item => <div className="schedule-row" key={item.id}>
      <span>{item.kind === 'interval' ? 'Recurring' : 'One time'}<small>{new Date(item.next_at).toLocaleString()}</small></span>
      <button className="icon-btn" aria-label="Disable schedule" onClick={() => api('/schedules/' + item.id, 'DELETE').then(reload).catch(e => fail(e.message))}><X size={16} /></button>
    </div>)}
  </div>;
}
