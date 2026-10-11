import { MarkerType, type Edge, type Node } from "@xyflow/react";
import type { PaperMapEdge, PaperMapNode, ResearchClaim, ResearchContext } from "../types";
import { domainLabel } from "./domainLabels";
import type { Language } from "./messages";

const coreKinds = new Set(["target", "background", "motivation", "problem", "method", "methodology", "experiment", "result", "contribution", "limitation", "claim"]);
export function isPrimaryNode(node: PaperMapNode) { return node.role === "target" || node.role === "core" || coreKinds.has(node.kind || "claim"); }
export function mapClaimForNode(context: ResearchContext, node?: PaperMapNode) {
  return context.claims.find(c => c.id === node?.claim_id)
    || context.claims.find(c => node?.claim_ids?.includes(c.id))
    || context.claims.find(c => c.id === node?.id);
}
function comparable(text: string) { return text.trim().replace(/\s+/gu, " ").replace(/[\s:：.。]+$/u, ""); }
function statementText(text: string) {
  if (/^当前材料未找到/u.test(text) || /^No [^\r\n;]+ source was found in the supplied material/iu.test(text)) return "";
  const prefix = /^(?:可用的[^\r\n：:]*来源\s*[:：]|Available [^\r\n:]* source\s*:)\s*/iu;
  if (prefix.test(text)) text = text.replace(prefix, "").replace(/\r?\n(?:本地模式保留原文|Local mode retains the excerpt)[\s\S]*$/iu, "").trim();
  text = text.replace(/^#{1,6}\s+(?:Background|Motivation|Problem|Methods?|Methodology|Experiments?|Results?|Contributions?|Limitations?)\b\s*[:：]?\s*/iu, "").trim();
  if (/^(?:Original paraphrase,? not paper text\.|Only this authored abstract-level note is bundled\.)/iu.test(text)) return "";
  return text;
}
function weightedUnits(text: string) {
  return Array.from(text).reduce((sum, char) => sum + (char.charCodeAt(0) > 255 ? 2 : 1), 0);
}
function completeSentence(text: string) {
  return /[。！？.!?]["'”’）)\]]*$/u.test(text)
    && !/(?:\.\.\.|…)["'”’）)\]]*$/u.test(text)
    && !/\b(?:Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|vs|etc|Fig|Eq|No|e\.g|i\.e)\.["'”’）)\]]*$/iu.test(text);
}
function shortStatement(text: string, language: Language) {
  if (weightedUnits(text) <= 72) return text;
  const intl = Intl as unknown as { Segmenter?: new (locale: string, options: { granularity: "sentence" }) => {
    segment: (value: string) => Iterable<{ segment: string }>;
  } };
  let first = "";
  if (intl.Segmenter) {
    for (const { segment } of new intl.Segmenter(language === "en" ? "en" : "zh", { granularity: "sentence" }).segment(text)) {
      first += segment;
      if (completeSentence(first.trim())) break;
    }
  } else first = text.match(/^[\s\S]*?[。！？](?:["'”’）)\]]*)/u)?.[0] || "";
  return completeSentence(first.trim()) ? first.trim() : text;
}
export function paperNodePresentation(node: PaperMapNode, claim: ResearchClaim | undefined, language: Language) {
  const kind = node.kind || "claim";
  const categories = new Set([kind, node.kind_label || "", domainLabel(kind, "zh-CN"), domainLabel(kind, "en")].map(value => comparable(value).toLowerCase()));
  const candidates = [node.label, node.plain_explanation, claim?.statement]
    .map(value => ({ original: value?.trim() || "", content: statementText(value?.trim() || "") }))
    .filter(value => value.content && !categories.has(comparable(value.content).toLowerCase()));
  let fullTitle = candidates[0]?.content || "";
  if (weightedUnits(fullTitle) > 72 && !completeSentence(fullTitle)) {
    const completeSource = candidates.slice(1).map(value => shortStatement(value.content, language))
      .find(value => value.startsWith(fullTitle) && completeSentence(value));
    if (completeSource) fullTitle = completeSource;
  }
  const title = shortStatement(fullTitle, language);
  function independentSummary(content: string) {
    if ([title, fullTitle].some(value => comparable(value) === comparable(content))) return "";
    for (const repeated of [fullTitle, title].filter(completeSentence)) {
      const at = content.indexOf(repeated);
      if (at > 0) return "";
      if (at === 0) content = content.slice(repeated.length).trim();
    }
    return completeSentence(content) ? shortStatement(content, language) : "";
  }
  // Long source explanations stay in details even when their first sentence is short.
  const summary = node.kind === "target" || node.role === "target" ? undefined : candidates.slice(1)
    .filter(value => weightedUnits(value.original) <= 110).map(value => independentSummary(value.content)).find(Boolean);
  return { title, fullTitle, summary, missing: !fullTitle };
}
export type PaperNodeData = { raw: PaperMapNode; primary: boolean; readingOrder?: number; branchCount?: number;
  onToggle?: (id: string) => void; measurementRevision?: number; [key: string]: unknown };
export type FlowPaperNode = Node<PaperNodeData>;

const nodeWidth = 260;
const columnGap = 56;
const rowGap = 64;
function dimensions(node: FlowPaperNode) {
  return { width: node.measured?.width || nodeWidth, height: node.measured?.height || 160 };
}
export function layoutMapNodes(nodes: FlowPaperNode[], edges: PaperMapEdge[], preserved: ReadonlySet<string> = new Set()): FlowPaperNode[] {
  const primary = nodes.filter(n => n.data.primary);
  const rowHeights: number[] = [];
  primary.forEach((node, index) => {
    const row = Math.floor(index / 3);
    rowHeights[row] = Math.max(rowHeights[row] || 0, dimensions(node).height);
  });
  const rowTops: number[] = [];
  rowHeights.forEach((height, row) => { rowTops[row] = row ? rowTops[row - 1] + rowHeights[row - 1] + rowGap : 0; });
  const placed = new Map(nodes.filter(n => preserved.has(n.id)).map(n => [n.id, n]));
  function free(position: { x: number; y: number }, node: FlowPaperNode) {
    const size = dimensions(node);
    return [...placed.values()].every(other => {
      const otherSize = dimensions(other);
      return position.x + size.width + columnGap / 2 <= other.position.x
        || other.position.x + otherSize.width + columnGap / 2 <= position.x
        || position.y + size.height + rowGap / 2 <= other.position.y
        || other.position.y + otherSize.height + rowGap / 2 <= position.y;
    });
  }
  primary.forEach((node, index) => {
    if (preserved.has(node.id)) return;
    const row = Math.floor(index / 3);
    const column = row % 2 ? 2 - index % 3 : index % 3;
    const position = { x: column * (nodeWidth + columnGap), y: rowTops[row] };
    // Saved/manual coordinates win; only newly placed nodes move around them.
    while (!free(position, node)) {
      position.y = Math.max(position.y + rowGap, ...[...placed.values()].filter(other => {
        const width = dimensions(other).width;
        return position.x < other.position.x + width + columnGap / 2
          && position.x + dimensions(node).width + columnGap / 2 > other.position.x;
      }).map(other => other.position.y + dimensions(other).height + rowGap));
    }
    placed.set(node.id, { ...node, position });
  });
  const owners = branchOwners(nodes, edges);
  const rank = new Map(primary.map((node, index) => [node.id, index]));
  nodes.filter(n => !n.data.primary).forEach((node, index) => {
    if (preserved.has(node.id)) return;
    const owner = [...(owners.get(node.id) || [])].sort((a, b) => rank.get(a)! - rank.get(b)!)[0];
    const parent = placed.get(owner);
    const origin = parent?.position || { x: 3 * (nodeWidth + columnGap), y: index * (dimensions(node).height + rowGap) };
    const stepX = Math.max(dimensions(node).width, parent ? dimensions(parent).width : nodeWidth) + columnGap;
    const stepY = Math.max(dimensions(node).height, parent ? dimensions(parent).height : 160) + rowGap;
    let position = { ...origin };
    if (!free(position, node)) {
      search: for (let radius = 1; radius <= nodes.length + 1; radius++) {
        const candidates: Array<{ x: number; y: number }> = [];
        for (let dy = -radius; dy <= radius; dy++) for (let dx = radius; dx >= -radius; dx--) {
          if (Math.max(Math.abs(dx), Math.abs(dy)) === radius) candidates.push({ x: origin.x + dx * stepX, y: origin.y + dy * stepY });
        }
        candidates.sort((a, b) => (a.x - origin.x) ** 2 + (a.y - origin.y) ** 2 - (b.x - origin.x) ** 2 - (b.y - origin.y) ** 2);
        for (const candidate of candidates) if (free(candidate, node)) { position = candidate; break search; }
      }
    }
    placed.set(node.id, { ...node, position });
  });
  return nodes.map(node => placed.get(node.id) || node);
}

export function createMapNodes(raw: PaperMapNode[], positions: Record<string, { x: number; y: number }> = {}, edges: PaperMapEdge[] = []): FlowPaperNode[] {
  let coreIndex = 0;
  const nodes: FlowPaperNode[] = raw.map(node => {
    const primary = isPrimaryNode(node);
    return { id: node.id, type: "paper", position: positions[node.id] || { x: 0, y: 0 },
      data: { raw: node, primary, readingOrder: primary ? ++coreIndex : undefined }, style: { width: nodeWidth }, selected: false };
  });
  return layoutMapNodes(nodes, edges, new Set(Object.keys(positions)));
}

export function reconcileMapNodes(previous: FlowPaperNode[], raw: PaperMapNode[], positions: Record<string, { x: number; y: number }> = {}): FlowPaperNode[] {
  const existing = new Map(previous.map(node => [node.id, node]));
  return createMapNodes(raw, positions).map(next => {
    const old = existing.get(next.id);
    return old ? { ...old, data: { ...old.data, ...next.data } } : next;
  });
}

export function branchOwners(nodes: FlowPaperNode[], edges: PaperMapEdge[]): Map<string, string[]> {
  const primary = new Set(nodes.filter(n => n.data.primary).map(n => n.id));
  const owners = new Map<string, string[]>();
  for (const parent of primary) {
    const queue = edges.filter(e => e.from === parent && !primary.has(e.to)).map(e => e.to);
    const visited = new Set<string>();
    while (queue.length) {
      const id = queue.shift()!;
      if (visited.has(id) || primary.has(id)) continue;
      visited.add(id);
      owners.set(id, [...(owners.get(id) || []), parent]);
      edges.filter(e => e.from === id && !primary.has(e.to)).forEach(e => queue.push(e.to));
    }
  }
  // Older maps occasionally orient resource edges toward their parent.
  edges.forEach(e => { if (primary.has(e.to) && !primary.has(e.from) && !owners.has(e.from)) owners.set(e.from, [e.to]); });
  return owners;
}
export function setBranchExpanded(expanded: string[], parent: string, open: boolean): string[] {
  return open ? [...new Set([...expanded, parent])] : expanded.filter(id => id !== parent);
}
export function projectMap(nodes: FlowPaperNode[], rawEdges: PaperMapEdge[], expanded: string[], selected: string) {
  const owners = branchOwners(nodes, rawEdges);
  const neighborhood = new Set([selected]);
  rawEdges.forEach(e => { if (e.from === selected) neighborhood.add(e.to); if (e.to === selected) neighborhood.add(e.from); });
  const hidden = new Set(nodes.filter(n => !n.data.primary && !(owners.get(n.id) || []).some(id => expanded.includes(id))).map(n => n.id));
  const ids = new Set(nodes.map(n => n.id));
  const positions = new Map(nodes.map(n => [n.id, n.position]));
  const edges: Edge[] = rawEdges.filter(e => ids.has(e.from) && ids.has(e.to)).map((e, i) => {
    const from = positions.get(e.from)!;
    const to = positions.get(e.to)!;
    const vertical = Math.abs(to.x - from.x) < 100 && Math.abs(to.y - from.y) > 120;
    const sourceSide = vertical ? to.y > from.y ? 'bottom' : 'top' : to.x > from.x ? 'right' : 'left';
    const targetSide = vertical ? to.y > from.y ? 'top' : 'bottom' : to.x > from.x ? 'left' : 'right';
    return {
    id: e.id || `${e.from}-${e.to}-${i}`, source: e.from, target: e.to, hidden: hidden.has(e.from) || hidden.has(e.to),
    sourceHandle: `out-${sourceSide}`, targetHandle: `in-${targetSide}`, type: 'smoothstep',
    markerEnd: { type: MarkerType.ArrowClosed }, animated: false,
    className: e.from === selected || e.to === selected ? "edge-focused active" : "",
    style: { stroke: e.from === selected || e.to === selected ? "#187C78" : "#B8C1CB", strokeWidth: e.from === selected || e.to === selected ? 2 : 1.2 },
  }; });
  return { nodes: nodes.map(n => ({ ...n, hidden: hidden.has(n.id), selected: n.id === selected,
    className: neighborhood.has(n.id) ? "node-neighbor neighbor" : selected && ids.has(selected) ? "node-dim" : "" })), edges, owners };
}
