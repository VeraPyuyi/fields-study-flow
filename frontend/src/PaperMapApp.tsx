import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Background, ControlButton, Controls, ReactFlow, ReactFlowProvider, useNodesState, useReactFlow } from "@xyflow/react";
import { Maximize, RotateCcw, ZoomIn, ZoomOut } from "lucide-react";
import type { Roadmap } from "./types";
import { WorkbenchProvider, useWorkbench } from "./workbench/WorkbenchProvider";
import { WorkbenchLayout, IconButton, useNarrowViewport } from "./workbench/WorkbenchLayout";
import { PaperNode } from "./workbench/PaperNode";
import { branchOwners, createMapNodes, layoutMapNodes, mapClaimForNode, paperNodePresentation, projectMap, reconcileMapNodes, setBranchExpanded, type FlowPaperNode } from "./workbench/mapState";
import { graphData, nodeForClaim } from "./workbench/adapter";
import { ContextPanel, DetailBlock } from "./workbench/ContextPanel";
import { Empty } from "./shared";
import { bindParagraph } from "./workbench/paragraphBinding";

const nodeTypes = { paper: PaperNode };
export function PaperMapApp({ roadmap }: { roadmap: Roadmap }) {
  return <WorkbenchProvider roadmap={roadmap}><ReactFlowProvider><PaperMapWorkbench /></ReactFlowProvider></WorkbenchProvider>;
}
function PaperMapWorkbench() {
  const { roadmap, context, study, t, language, showContext } = useWorkbench();
  const raw = useMemo(() => graphData(roadmap, context), [roadmap, context]);
  const initialNodes = useRef<FlowPaperNode[] | null>(null);
  if (!initialNodes.current) initialNodes.current = createMapNodes(raw.nodes, study.state.graph.positions, raw.edges);
  const [nodes, setNodes, onNodesChange] = useNodesState<FlowPaperNode>(initialNodes.current);
  const { fitView, setViewport, zoomIn, zoomOut } = useReactFlow();
  const initialized = useRef(false);
  const positioned = useRef(new Set(Object.keys(study.state.graph.positions)));
  const pendingLayout = useRef(true);
  const shouldFit = useRef(!study.state.graph.viewport);
  const graphState = useRef(study.state.graph);
  graphState.current = study.state.graph;
  const layoutImportRevision = useRef(study.importRevision);
  const [measurementRevision, setMeasurementRevision] = useState(0);
  const [fitRevision, setFitRevision] = useState(0);
  const mobile = useNarrowViewport("(max-width: 767px)");
  const [selectedId, setSelectedId] = useState(() => {
    const id = readHash();
    return nodeForClaim(raw.nodes, context, id)?.id || study.state.graph.selected || raw.nodes[0]?.id || "";
  });
  const expanded = study.state.graph.expanded;
  useEffect(() => {
    setNodes(previous => reconcileMapNodes(previous, raw.nodes, study.state.graph.positions));
  }, [raw.nodes, setNodes]);
  useEffect(() => {
    if (!study.importRevision) return;
    positioned.current = new Set(Object.keys(study.state.graph.positions));
    pendingLayout.current = true;
    shouldFit.current = !study.state.graph.viewport;
    setMeasurementRevision(v => v + 1);
    setNodes(createMapNodes(raw.nodes, study.state.graph.positions, raw.edges));
    setSelectedId(study.state.graph.selected || nodeForClaim(raw.nodes, context, study.state.selection.claimId)?.id || raw.nodes[0]?.id || "");
    if (study.state.graph.viewport) void setViewport(study.state.graph.viewport);
    // Only an explicit import can replace coordinates; branch and viewport changes cannot.
  }, [study.importRevision, setNodes, setViewport]);
  const toggle = useCallback((id: string) => {
    const open = !graphState.current.expanded.includes(id);
    const nextExpanded = setBranchExpanded(graphState.current.expanded, id, open);
    graphState.current = { ...graphState.current, expanded: nextExpanded };
    study.updateGraph({ expanded: nextExpanded });
    const owners = branchOwners(nodes, raw.edges).get(selectedId);
    if (!open && owners?.includes(id) && !owners.some(owner => nextExpanded.includes(owner))) {
      setSelectedId(id); const claim = mapClaimForNode(context, raw.nodes.find(n => n.id === id));
      study.select({ claimId: claim?.id || id, stepId: undefined }); study.updateGraph({ selected: id });
    }
  }, [study.updateGraph, study.select, nodes, raw, selectedId, context]);
  const projection = useMemo(() => projectMap(nodes, raw.edges, expanded, selectedId), [nodes, raw.edges, expanded, selectedId]);
  const viewNodes = useMemo(() => projection.nodes.map(n => ({ ...n, data: { ...n.data,
    branchCount: [...projection.owners.values()].filter(owners => owners.includes(n.id)).length,
    onToggle: toggle, measurementRevision } })), [projection, toggle, measurementRevision]);
  const fitVisible = useCallback(() => fitView({ nodes: projection.nodes.filter(n => !n.hidden).map(n => ({ id: n.id })),
    includeHiddenNodes: false, padding: 0.06, minZoom: mobile ? 0.2 : 0.75, maxZoom: 1, duration: 0 }), [fitView, projection.nodes, mobile]);
  useEffect(() => {
    if (layoutImportRevision.current !== study.importRevision) {
      layoutImportRevision.current = study.importRevision;
      return;
    }
    const visible = projection.nodes.filter(n => !n.hidden);
    const waiting = pendingLayout.current ? visible : visible.filter(n => !positioned.current.has(n.id));
    if (!waiting.length || waiting.some(n => !n.measured?.height || !n.measured?.width)) return;
    const firstLayout = pendingLayout.current;
    pendingLayout.current = false;
    const laidOut = layoutMapNodes(nodes, raw.edges, positioned.current);
    visible.forEach(n => positioned.current.add(n.id));
    setNodes(laidOut);
    const positions = { ...graphState.current.positions, ...Object.fromEntries(laidOut
      .filter(n => positioned.current.has(n.id)).map(n => [n.id, n.position])) };
    graphState.current = { ...graphState.current, positions };
    study.updateGraph({ positions });
    if (firstLayout && shouldFit.current) { shouldFit.current = false; setFitRevision(v => v + 1); }
  }, [nodes, raw.edges, projection.nodes, measurementRevision, study.importRevision, setNodes, study.updateGraph]);
  useEffect(() => {
    if (fitRevision) void fitVisible();
    // A new callback from selection, language or panel changes must not refit the canvas.
  }, [fitRevision]);
  const selected = raw.nodes.find(n => n.id === selectedId) || raw.nodes[0];
  const claim = mapClaimForNode(context, selected);
  const selectedPresentation = selected ? paperNodePresentation(selected, claim, language) : undefined;
  const anchorIds = [...new Set([...(selected?.anchor_ids || []), ...context.claims
    .filter(c => c.id === claim?.id || selected?.claim_ids?.includes(c.id)).flatMap(c => c.anchor_ids)])];
  const selectNode = useCallback((id: string, reveal = true) => {
    setSelectedId(id);
    const claim = mapClaimForNode(context, raw.nodes.find(n => n.id === id));
    const step = context.learning_steps.find(s => s.claim_ids.includes(claim?.id || id));
    const segment = claim ? roadmap.paper_lens?.segments?.find(s => bindParagraph(context, s).claim?.id === claim.id) : undefined;
    study.select({ claimId: claim?.id || id, stepId: step?.id, anchorId: claim?.anchor_ids[0], segmentId: segment?.id, taskId: undefined });
    study.updateGraph({ selected: id });
    history.replaceState(null, "", `#${encodeURIComponent(id)}`);
    if (reveal) showContext();
  }, [context, raw.nodes, roadmap.paper_lens?.segments, study.select, study.updateGraph, showContext]);
  useEffect(() => {
    function onHash() {
      const id = readHash();
      if (!id) return;
      const node = nodeForClaim(raw.nodes, context, id);
      if (node) selectNode(node.id);
    }
    onHash();
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [raw.nodes, selectNode]);
  useEffect(() => {
    const id = study.state.selection.claimId;
    if (!id) return;
    const node = nodeForClaim(raw.nodes, context, id);
    if (node) {
      if (node.id !== selectedId) setSelectedId(node.id);
      const owners = projection.owners.get(node.id);
      if (owners?.length && !owners.some(owner => expanded.includes(owner))) study.updateGraph({ expanded: [...new Set([...expanded, ...owners])] });
    }
  }, [study.state.selection.claimId, raw.nodes, context, selectedId, projection.owners, expanded, study.updateGraph]);
  function reset() {
    positioned.current.clear();
    pendingLayout.current = true;
    shouldFit.current = true;
    setMeasurementRevision(v => v + 1);
    const resetNodes = createMapNodes(raw.nodes, {}, raw.edges);
    setNodes(resetNodes);
    graphState.current = { ...graphState.current, positions: {}, viewport: undefined };
    study.updateGraph({ positions: {}, viewport: undefined });
  }
  return <WorkbenchLayout page="paper_map" context={<ContextPanel title={selectedPresentation?.fullTitle || selected?.label || t("missing")} claimId={claim?.id} anchorIds={anchorIds} resources={selected?.related_resources}
    evidence={claim?.anchor_ids.length ? [] : selected?.evidence}>
    <DetailBlock title={t("explanation")} text={selected?.plain_explanation || claim?.statement} />
    {claim?.statement && claim.statement !== selected?.plain_explanation && claim.statement !== selected?.label
      && selected?.plain_explanation && <DetailBlock title={t("claim")} text={claim.statement} />}
    <DetailBlock title={t("why")} text={selected?.why_it_matters} />
    <DetailBlock title={t("connection")} text={selected?.connection} />
    <DetailBlock title={t("talking")} text={selected?.talking_point} />
  </ContextPanel>}>
    <div className="graph-workspace">
      <div className="surface-toolbar"><h2>{t("graph")}</h2><div className="button-row">
        {mobile && <><IconButton label={t("zoomIn")} onClick={() => void zoomIn()}><ZoomIn size={17} /></IconButton>
          <IconButton label={t("zoomOut")} onClick={() => void zoomOut()}><ZoomOut size={17} /></IconButton></>}
        <IconButton label={t("fit")} onClick={() => void fitVisible()}><Maximize size={17} /></IconButton>
        <IconButton label={t("reset")} onClick={reset}><RotateCcw size={17} /></IconButton>
      </div></div>
      <div className="flow-shell" data-paper-map-canvas>
        {nodes.length ? <ReactFlow nodes={viewNodes} edges={projection.edges} nodeTypes={nodeTypes} onNodesChange={onNodesChange}
          defaultViewport={study.state.graph.viewport} minZoom={mobile ? 0.2 : 0.75} maxZoom={2}
          onInit={instance => { if (initialized.current) return; initialized.current = true;
            if (study.state.graph.viewport) void instance.setViewport(study.state.graph.viewport); }}
          onNodeClick={(_, node) => selectNode(node.id)} onNodeDragStart={(_, node) => positioned.current.add(node.id)}
          onNodeDragStop={(_, node) => { positioned.current.add(node.id);
            const positions = { ...graphState.current.positions, [node.id]: node.position };
            graphState.current = { ...graphState.current, positions }; study.updateGraph({ positions }); }}
          onMoveEnd={(_, viewport) => study.updateGraph({ viewport })} nodesConnectable={false} nodesDraggable={!mobile}
          deleteKeyCode={null} zoomOnDoubleClick={false} proOptions={{ hideAttribution: true }}>
          <Background color="#DDE2E7" gap={22} /><Controls showInteractive={false} showZoom={false} showFitView={false}>
            <ControlButton title={t("zoomIn")} aria-label={t("zoomIn")} onClick={() => void zoomIn()}><ZoomIn size={17} /></ControlButton>
            <ControlButton title={t("zoomOut")} aria-label={t("zoomOut")} onClick={() => void zoomOut()}><ZoomOut size={17} /></ControlButton>
            <ControlButton title={t("fit")} aria-label={t("fit")} onClick={() => void fitVisible()}><Maximize size={17} /></ControlButton>
          </Controls>
        </ReactFlow> : <Empty>{t("noNodes")}</Empty>}
      </div>
      {mobile && <nav className="mobile-node-list" aria-label={t("nodeList")}>{projection.nodes.filter(n => !n.hidden).map(n => {
        const presentation = paperNodePresentation(n.data.raw, mapClaimForNode(context, n.data.raw), language);
        return <button type="button" key={n.id} aria-pressed={n.id === selectedId} onClick={() => selectNode(n.id)}>
          {n.data.readingOrder ? `${String(n.data.readingOrder).padStart(2, "0")} ` : ""}{presentation.title || t("missing")}</button>;
      })}</nav>}
    </div>
  </WorkbenchLayout>;
}
export function readHash() { try { return decodeURIComponent(location.hash.slice(1)); } catch { return ""; } }
