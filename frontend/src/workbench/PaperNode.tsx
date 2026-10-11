import { memo, useEffect } from "react";
import { Handle, Position, useUpdateNodeInternals, type NodeProps } from "@xyflow/react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { mapClaimForNode, paperNodePresentation, type FlowPaperNode } from "./mapState";
import { useWorkbench } from "./WorkbenchProvider";
import { domainLabel } from "./domainLabels";

export const PaperNode = memo(function PaperNode({ id, data, selected }: NodeProps<FlowPaperNode>) {
  const { context, study, t, language } = useWorkbench();
  const updateInternals = useUpdateNodeInternals();
  const claim = mapClaimForNode(context, data.raw);
  const presentation = paperNodePresentation(data.raw, claim, language);
  useEffect(() => {
    const frame = requestAnimationFrame(() => updateInternals(id));
    return () => cancelAnimationFrame(frame);
  }, [id, presentation.title, presentation.summary, data.measurementRevision, language, updateInternals]);
  const expanded = study.state.graph.expanded.includes(id);
  const branchCount = Number(data.branchCount || 0);
  const evidenceStatus = claim?.evidence_status || data.raw.evidence_status;
  const status = presentation.missing ? "missing" : evidenceStatus === "located" ? "located" : evidenceStatus === "partial" ? "partial" : evidenceStatus === "stale" ? "source_stale" : "missing";
  return <div className={`map-node map-node-${data.raw.kind || "claim"} ${selected ? "selected" : ""}`}>
    {([['left', Position.Left], ['right', Position.Right], ['top', Position.Top], ['bottom', Position.Bottom]] as const).map(([side, position]) => <span key={side}>
      <Handle id={`in-${side}`} type="target" position={position} />
      <Handle id={`out-${side}`} type="source" position={position} />
    </span>)}
    <div className="node-kind">{data.readingOrder && <span className="node-order">{String(data.readingOrder).padStart(2, "0")}</span>}
      <span>{domainLabel(data.raw.kind || "claim", language)}</span></div>
    <div className="node-title" title={presentation.fullTitle || t("missing")}>{presentation.title || t("missing")}</div>
    {presentation.summary && <div className="node-summary">{presentation.summary}</div>}
    <div className="node-footer"><span className={`node-status status-${status}`} title={t(status)}>{t(presentation.missing ? "evidenceMissing" : status)}</span>
      {!!branchCount && <button type="button" className="icon-button node-branch-toggle nodrag nopan" title={`${t(expanded ? "collapse" : "expand")} (${branchCount})`} aria-label={`${t(expanded ? "collapse" : "expand")} ${data.raw.label || id}`} aria-expanded={expanded}
        aria-describedby={`${id}-branch-count`} onClick={e => { e.stopPropagation(); data.onToggle?.(id); }}>
        {expanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}<span id={`${id}-branch-count`} className="node-branch-count">{branchCount}</span></button>}
    </div>
  </div>;
});
