import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ComponentType, ReactNode } from "react";
import type { NodeChange } from "@xyflow/react";
import type { PaperMapEdge, PaperMapNode, ResearchContext, Roadmap } from "../types";
import { PaperMapApp } from "../PaperMapApp";
import * as mapState from "./mapState";
import type { FlowPaperNode, PaperNodeData } from "./mapState";
import { createStudyState } from "./useStudyState";

type FlowProps = {
  minZoom?: number;
  nodes: FlowPaperNode[];
  edges: Array<{ id: string; hidden?: boolean; className?: string }>;
  nodeTypes: { paper: ComponentType<{ id: string; data: PaperNodeData; selected: boolean }> };
  onNodesChange: (changes: NodeChange<FlowPaperNode>[]) => void;
  onNodeClick: (event: unknown, node: FlowPaperNode) => void;
  onNodeDragStart?: (event: unknown, node: FlowPaperNode) => void;
  onNodeDragStop: (event: unknown, node: FlowPaperNode) => void;
  onInit?: (instance: unknown) => void;
  children?: ReactNode;
};
const flow = vi.hoisted(() => ({ props: undefined as unknown,
  fitView: vi.fn(() => Promise.resolve(true)), setViewport: vi.fn(() => Promise.resolve(true)),
  zoomIn: vi.fn(), zoomOut: vi.fn(), updateInternals: vi.fn() }));

// jsdom has no canvas geometry; keep the real node-state reducer and inject measured sizes.
vi.mock("@xyflow/react", async importOriginal => {
  const actual = await importOriginal<typeof import("@xyflow/react")>();
  const { useEffect } = await import("react");
  return { ...actual,
    useReactFlow: () => flow,
    useUpdateNodeInternals: () => flow.updateInternals,
    Handle: () => null,
    Background: () => null,
    Controls: ({ children }: { children: ReactNode }) => <div>{children}</div>,
    ControlButton: ({ children, ...props }: { children: ReactNode }) => <button {...props}>{children}</button>,
    ReactFlow: (props: FlowProps) => {
      flow.props = props;
      useEffect(() => { props.onInit?.(flow); }, []);
      const Node = props.nodeTypes.paper;
      return <div data-testid="flow">{props.nodes.filter(n => !n.hidden).map(node =>
        <div key={node.id} data-testid={`node-${node.id}`} onClick={e => props.onNodeClick(e, node)}>
          <Node id={node.id} data={node.data} selected={!!node.selected} />
        </div>)}{props.children}</div>;
    },
  };
});

afterEach(() => {
  cleanup(); localStorage.clear(); history.replaceState(null, "", location.pathname);
  vi.clearAllMocks(); flow.props = undefined;
});

function context(): ResearchContext {
  return { schema_version: 1, bundle_id: "map-presentation", snapshot_id: "v1", sources: [], anchors: [],
    claims: [], relations: [], learning_steps: [] };
}
const rawNodes: PaperMapNode[] = [
  { id: "a", kind: "background", role: "core", label: "A grounded background statement." },
  { id: "b", kind: "method", role: "core", label: "A grounded method statement." },
  { id: "c", kind: "result", role: "core", label: "A grounded result statement." },
  { id: "d", kind: "limitation", role: "core", label: "A grounded limitation statement." },
  { id: "shared", kind: "resource", label: "Shared source" },
  { id: "child", kind: "evidence", label: "Source excerpt" },
];
const rawEdges: PaperMapEdge[] = [
  { from: "a", to: "b" }, { from: "b", to: "c" }, { from: "c", to: "d" },
  { from: "a", to: "shared" }, { from: "b", to: "shared" }, { from: "shared", to: "child" },
];
function roadmap(nodes = rawNodes, edges = rawEdges): Roadmap {
  return { profile: { output_language: "en" }, research_context: context(), paper_map: { nodes, edges } };
}
function currentFlow() { return flow.props as FlowProps; }
function measure(heights: Record<string, number> = { a: 330, b: 170, c: 230, d: 180 }) {
  act(() => currentFlow().onNodesChange(Object.entries(heights).map(([id, height]) =>
    ({ id, type: "dimensions", dimensions: { width: 260, height } }))));
}
function positions(nodes = currentFlow().nodes) { return Object.fromEntries(nodes.map(n => [n.id, n.position])); }
function drag(id: string, position: { x: number; y: number }) {
  act(() => {
    const props = currentFlow();
    const node = props.nodes.find(n => n.id === id)!;
    props.onNodeDragStart?.(null, node);
    props.onNodesChange([{ id, type: "position", position, dragging: true }]);
    props.onNodeDragStop(null, { ...node, position });
  });
}
function overlaps(a: FlowPaperNode, b: FlowPaperNode) {
  return a.position.x < b.position.x + (b.measured?.width || 260)
    && a.position.x + (a.measured?.width || 260) > b.position.x
    && a.position.y < b.position.y + (b.measured?.height || 160)
    && a.position.y + (a.measured?.height || 160) > b.position.y;
}

describe("Paper Map presentation", () => {
  it("fits the entire mobile preview while keeping the readable node list", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
    try {
      render(<PaperMapApp roadmap={roadmap()} />);
      measure();
      expect(currentFlow().minZoom).toBe(0.2);
      expect(flow.fitView).toHaveBeenLastCalledWith(expect.objectContaining({ minZoom: 0.2, includeHiddenNodes: false }));
      expect(document.querySelector(".mobile-node-list")).toBeInTheDocument();
    } finally { vi.unstubAllGlobals(); }
  });
  it("opens initial deep-linked branches without changing an existing viewport or coordinates", () => {
    const state = createStudyState(context());
    state.graph.positions = { a: { x: 50, y: 60 }, shared: { x: 600, y: 400 } };
    state.graph.viewport = { x: 8, y: 9, zoom: 0.9 };
    localStorage.setItem("fields-study-flow:study:v1:map-presentation", JSON.stringify(state));
    history.replaceState(null, "", "#child");
    render(<PaperMapApp roadmap={roadmap()} />);
    expect(currentFlow().nodes.find(n => n.id === "child")).toMatchObject({ hidden: false, selected: true });
    expect(positions().a).toEqual({ x: 50, y: 60 });
    expect(flow.fitView).not.toHaveBeenCalled();
  });

  it("recovers a truncated title only from its complete supplied source sentence", () => {
    const full = "The method combines language-model reasoning with explicit tree search to compare possible plans.";
    const raw = { id: "method", kind: "methodology", label: full.slice(0, 81), plain_explanation: `可用的方法来源：${full}\n本地模式保留原文；尚未验证。` };
    expect(mapState.paperNodePresentation(raw, undefined, "zh-CN").title).toBe(full);
    expect(mapState.paperNodePresentation({ ...raw, plain_explanation: "An unrelated supplied sentence." }, undefined, "en").title).toBe(raw.label);
  });

  it("removes Markdown section markers from display but never invents a viewpoint from source provenance", () => {
    expect(mapState.paperNodePresentation({ id: "problem", kind: "problem", label: "## Problem Check the legal actions." }, undefined, "en").title).toBe("Check the legal actions.");
    expect(mapState.paperNodePresentation({ id: "background", kind: "background", label: "Original paraphrase, not paper text." }, undefined, "en").missing).toBe(true);
    expect(mapState.paperNodePresentation({ id: "problem", kind: "problem", label: "问题", plain_explanation: "可用的问题来源：## Problem Check the legal actions.\n本地模式保留原文；尚未验证。" }, undefined, "zh-CN").title).toBe("Check the legal actions.");
    expect(mapState.paperNodePresentation({ id: "background", kind: "background", label: "背景", plain_explanation: "Original paraphrase, not paper text. Source: an authored example." }, undefined, "en").missing).toBe(true);
  });
  it("keeps a real complete sentence for a long core title and the unabridged text in details", () => {
    const first = "The method preserves the measured constraints under the stated experimental conditions.";
    const full = `${first} Additional qualifications remain part of the original statement.`;
    render(<PaperMapApp roadmap={roadmap([{ id: "long", kind: "method", role: "core", label: full }], [])} />);
    const node = screen.getByTestId("node-long");
    expect(node.querySelector(".node-title")).toHaveTextContent(first);
    expect(node.querySelector(".node-title")?.textContent).toBe(first);
    expect(node.querySelector(".node-title")?.textContent).not.toMatch(/\u2026|\.\.\./);
    expect(within(document.querySelector(".context-panel") as HTMLElement).getByText(full)).toBeInTheDocument();
    expect(node.querySelector(".node-kind")).toHaveTextContent("Method");
    expect(node.querySelector(".node-order")).toHaveTextContent("01");
  });

  it("replaces a repeated category title with the supplied explanation, never background/background", () => {
    render(<PaperMapApp roadmap={roadmap([{ id: "category", kind: "background", label: "背景",
      plain_explanation: "Planning actions must satisfy symbolic preconditions." }], [])} />);
    const node = screen.getByTestId("node-category");
    expect(node.querySelector(".node-kind")).toHaveTextContent("Background");
    expect(node.querySelector(".node-title")).toHaveTextContent("Planning actions must satisfy symbolic preconditions.");
    expect(node.querySelector(".node-title")?.textContent).not.toBe("背景");
    expect(node.querySelector(".node-summary")).toBeNull();
  });

  it("uses an explicitly linked claim but does not borrow a claim merely sharing the same kind", () => {
    const report = roadmap([{ id: "linked", kind: "method", label: "Method", claim_id: "claim" },
      { id: "unbound", kind: "method", label: "Method" }], []);
    report.research_context!.claims = [{ id: "claim", kind: "method", statement: "Only this bound node uses this statement.",
      anchor_ids: [], evidence_status: "missing" }];
    render(<PaperMapApp roadmap={report} />);
    expect(screen.getByTestId("node-linked").querySelector(".node-title")).toHaveTextContent("Only this bound node uses this statement.");
    expect(screen.getByTestId("node-unbound").querySelector(".node-title")).toHaveTextContent("Material missing");
    fireEvent.click(screen.getByTestId("node-unbound"));
    expect(document.querySelector(".context-panel")?.textContent).not.toContain("Only this bound node uses this statement.");
  });

  it("retains an unsplittable long statement without ellipsis and shows a distinct supplied summary", () => {
    const full = "A supplied title with no sentence terminator and all of its original scientific qualifications ".repeat(3).trim();
    render(<PaperMapApp roadmap={roadmap([{ id: "whole", kind: "result", role: "core", label: full,
      plain_explanation: "The supplied experiment compares the two measured conditions." }], [])} />);
    const node = screen.getByTestId("node-whole");
    expect(node.querySelector(".node-title")?.textContent).toBe(full);
    expect(node.querySelector(".node-summary")).toHaveTextContent("The supplied experiment compares the two measured conditions.");
  });

  it("keeps a long source explanation in details rather than putting its excerpt or full text in the node summary", () => {
    const explanation = `Available method source: the local material supplies an excerpt. ${"Original experimental conditions remain explicit. ".repeat(12)}\nLocal mode retains the supplied original text.`;
    render(<PaperMapApp roadmap={roadmap([{ id: "source", kind: "method", label: "PDDL-Instruct",
      plain_explanation: explanation }], [])} />);
    expect(screen.getByTestId("node-source").querySelector(".node-summary")).toBeNull();
    expect(document.querySelector(".context-panel .detail-section p")?.textContent).toBe(explanation);
  });

  it("limits summaries to complete short sentences of at most 110 weighted character units", () => {
    const node = { id: "summary", kind: "result", label: "A measured comparison" };
    const brief = `${"a".repeat(109)}.`;
    expect(mapState.paperNodePresentation({ ...node, plain_explanation: brief }, undefined, "en").summary).toBe(brief);
    expect(mapState.paperNodePresentation({ ...node, plain_explanation: `${"a".repeat(110)}.` }, undefined, "en").summary).toBeUndefined();
    const chinese = `${"条".repeat(54)}。`;
    expect(mapState.paperNodePresentation({ ...node, plain_explanation: chinese }, undefined, "zh-CN").summary).toBe(chinese);
    expect(mapState.paperNodePresentation({ ...node, plain_explanation: `${"条".repeat(55)}。` }, undefined, "zh-CN").summary).toBeUndefined();
    expect(mapState.paperNodePresentation({ ...node, plain_explanation: "An incomplete supporting fragment" }, undefined, "en").summary).toBeUndefined();
  });

  it("does not repeat a title sentence after stripping a supplied source preface", () => {
    const title = "The conditions differ.";
    const node = { id: "duplicate", kind: "result", label: title };
    expect(mapState.paperNodePresentation({ ...node, plain_explanation: `Available result source: ${title}` }, undefined, "en").summary).toBeUndefined();
    expect(mapState.paperNodePresentation({ ...node, plain_explanation: `可用的结果来源：${title}` }, undefined, "zh-CN").summary).toBeUndefined();
    const independent = "An independent constraint applies.";
    expect(mapState.paperNodePresentation({ ...node, plain_explanation: `Available result source: ${title} ${independent}` }, undefined, "en").summary).toBe(independent);
  });

  it("retains distinct measured units in the graph summary", () => {
    expect(mapState.paperNodePresentation({ id: "power", kind: "result", label: "The measured power is 10 mW.",
      plain_explanation: "The measured power is 10 MW." }, undefined, "en").summary).toBe("The measured power is 10 MW.");
  });

  it("shows the supplied source sentence rather than the local-mode preface as a category fallback title", () => {
    const statement = "动作必须满足给定的前置条件。";
    const raw = `可用的问题来源：${statement}\n本地模式保留原文；这些片段不等于完整章节或已验证结论。`;
    const presentation = mapState.paperNodePresentation({ id: "fallback", kind: "problem", label: "问题", plain_explanation: raw }, undefined, "zh-CN");
    expect(presentation.title).toBe(statement);
    expect(presentation.summary).toBeUndefined();
  });

  it("does not turn a missing-material template or a located page into a concrete viewpoint", () => {
    const zh = "当前材料未找到贡献来源，不能据此补写论文内容。";
    const en = "No limitation source was found in the supplied material; this part cannot be reconstructed.";
    render(<PaperMapApp roadmap={roadmap([
      { id: "missing-zh", kind: "contribution", label: "贡献", plain_explanation: zh, evidence_status: "located" },
      { id: "missing-en", kind: "limitation", label: "Limitation", plain_explanation: en, evidence_status: "located" },
    ], [])} />);
    for (const id of ["missing-zh", "missing-en"]) {
      const node = screen.getByTestId(`node-${id}`);
      expect(node.querySelector(".node-title")).toHaveTextContent("Material missing");
      expect(node.querySelector(".node-status")).toHaveClass("status-missing");
      expect(node.querySelector(".node-summary")).toBeNull();
    }
    expect(document.querySelector(".context-panel .detail-section p")?.textContent).toBe(zh);
    expect(mapState.paperNodePresentation({ id: "missing", kind: "limitation", label: "Limitation", plain_explanation: en }, undefined, "en").missing).toBe(true);
  });

  it("omits the target node's repeated introductory summary", () => {
    const target = { id: "target", kind: "target", role: "target", label: "A planning paper",
      plain_explanation: "这张图围绕目标论文组织背景、方法与实验。" };
    expect(mapState.paperNodePresentation(target, undefined, "zh-CN").summary).toBeUndefined();
  });

  it("shows branch counts and changes buttons/statuses using the existing language environment", () => {
    render(<PaperMapApp roadmap={roadmap()} />);
    const node = screen.getByTestId("node-a");
    const button = within(node).getByRole("button", { name: /Expand branches/ });
    expect(button).toHaveTextContent("2");
    expect(node.querySelector(".node-status")).toHaveTextContent("Material missing");
    fireEvent.change(screen.getByLabelText("Interface language"), { target: { value: "zh-CN" } });
    expect(within(node).getByRole("button", { name: /展开分支/ })).toHaveTextContent("2");
    expect(node.querySelector(".node-status")).toHaveTextContent("材料待补");
    expect(node.querySelector(".node-title")).toHaveTextContent(rawNodes[0].label!);
  });

  it("keeps the complete English text rather than splitting abbreviations without a sentence segmenter", () => {
    const full = "Dr. Smith reported a 0.05 reduction under the stated experimental conditions. These conditions must remain explicit.";
    vi.stubGlobal("Intl", { ...Intl, Segmenter: undefined });
    try {
      expect(mapState.paperNodePresentation({ id: "literal", kind: "result", label: full }, undefined, "en").title).toBe(full);
    } finally { vi.unstubAllGlobals(); }
  });

  it("does not mistake an abbreviated name for the first complete statement with the native segmenter", () => {
    const first = "Dr. Smith reported a 0.05 reduction under the stated experimental conditions.";
    const full = `${first} These conditions must remain explicit.`;
    expect(mapState.paperNodePresentation({ id: "name", kind: "result", label: full }, undefined, "en").title).toBe(first);
  });

  it("uses the first complete Chinese sentence without losing the supplied qualifications", () => {
    const first = "该实验仅比较给定设置下的两种条件，不代表模型在其他场景下同样有效。";
    const full = `${first}后续限定条件和原始测量记录仍需查阅。`;
    const presentation = mapState.paperNodePresentation({ id: "zh", kind: "result", label: full }, undefined, "zh-CN");
    expect(presentation.title).toBe(first);
    expect(presentation.fullTitle).toBe(full);
  });
});

describe("measured layout and stable coordinates", () => {
  it("opens details for a valid explicit hash without moving coordinates or refitting", () => {
    render(<PaperMapApp roadmap={roadmap()} />);
    measure();
    expect(document.querySelector(".workbench")).toHaveAttribute("data-right-open", "false");
    const before = positions();
    act(() => { location.hash = "b"; window.dispatchEvent(new Event("hashchange")); });
    expect(document.querySelector(".workbench")).toHaveAttribute("data-right-open", "true");
    expect(screen.getByRole("heading", { name: rawNodes[1].label! })).toBeInTheDocument();
    expect(positions()).toEqual(before);
    expect(flow.fitView).toHaveBeenCalledTimes(1);
  });

  it("opens incoming linked-claim details while preserving stored positions and viewport", () => {
    const report = roadmap();
    report.paper_map!.nodes = rawNodes.map(n => n.id === "b" ? { ...n, claim_id: "method-claim" } : n);
    report.research_context!.claims = [{ id: "method-claim", kind: "method", statement: "The bound claim.", anchor_ids: [], evidence_status: "missing" }];
    const saved = createStudyState(report.research_context!);
    saved.graph.positions.b = { x: 91, y: 123 };
    saved.graph.viewport = { x: 50, y: 60, zoom: 0.8 };
    localStorage.setItem("fields-study-flow:study:v1:map-presentation", JSON.stringify(saved));
    history.replaceState(null, "", "#method-claim");
    render(<PaperMapApp roadmap={report} />);
    measure();
    expect(screen.getByRole("heading", { name: rawNodes[1].label! })).toBeInTheDocument();
    expect(positions().b).toEqual(saved.graph.positions.b);
    expect(flow.setViewport).toHaveBeenLastCalledWith(saved.graph.viewport);
    expect(flow.fitView).not.toHaveBeenCalled();
  });

  it("lays out three-column serpentine rows using actual maximum row heights", () => {
    const nodes = mapState.createMapNodes(rawNodes).map(n => ({ ...n, measured: { width: 260,
      height: ({ a: 330, b: 170, c: 230, d: 180 } as Record<string, number>)[n.id] || 210 } }));
    const laidOut = mapState.layoutMapNodes(nodes, rawEdges);
    const [a, b, c, d] = laidOut;
    expect(a.style?.width).toBe(260);
    expect(a.position.y).toBe(b.position.y);
    expect(b.position.y).toBe(c.position.y);
    expect(a.position.x).toBeLessThan(b.position.x);
    expect(b.position.x).toBeLessThan(c.position.x);
    expect(d.position.x).toBe(c.position.x);
    expect(d.position.y).toBeGreaterThan(a.position.y + 330);
    for (let i = 0; i < laidOut.length; i++) for (let j = i + 1; j < laidOut.length; j++)
      expect(overlaps(laidOut[i], laidOut[j])).toBe(false);
    expect(positions(mapState.layoutMapNodes(nodes, rawEdges))).toEqual(positions(laidOut));
    expect(Math.abs(laidOut[4].position.x - a.position.x)).toBeLessThanOrEqual(632);
  });

  it("waits for measured core heights, fits once, and does not refit or reposition on selection/language/panel changes", () => {
    render(<PaperMapApp roadmap={roadmap()} />);
    expect(flow.fitView).not.toHaveBeenCalled();
    measure();
    const before = positions();
    expect(before.d.y).toBeGreaterThan(before.a.y + 330);
    expect(flow.fitView).toHaveBeenCalledTimes(1);
    expect(flow.fitView).toHaveBeenLastCalledWith(expect.objectContaining({ minZoom: 0.75 }));
    expect(currentFlow().minZoom).toBe(0.75);
    drag("b", { x: 71, y: 93 });
    const dragged = positions();
    fireEvent.click(screen.getByTestId("node-c"));
    fireEvent.change(screen.getByLabelText("Interface language"), { target: { value: "zh-CN" } });
    fireEvent.click(screen.getByRole("button", { name: "收起上下文" }));
    measure({ a: 450, b: 300, c: 340, d: 270 });
    expect(positions()).toEqual(dragged);
    expect(flow.fitView).toHaveBeenCalledTimes(1);
  });

  it("preserves a drag performed before initial measurements arrive", () => {
    render(<PaperMapApp roadmap={roadmap()} />);
    drag("a", { x: -121, y: 287 });
    measure();
    expect(positions().a).toEqual({ x: -121, y: 287 });
  });

  it("preserves legacy stored position keys and viewport on initial measurement", () => {
    const report = roadmap();
    const saved = createStudyState(report.research_context!);
    saved.graph.positions.b = { x: 91, y: 123 };
    saved.graph.viewport = { x: 40, y: 50, zoom: 0.8 };
    localStorage.setItem("fields-study-flow:study:v1:map-presentation", JSON.stringify(saved));
    render(<PaperMapApp roadmap={report} />);
    measure();
    expect(positions().b).toEqual({ x: 91, y: 123 });
    expect(flow.setViewport).toHaveBeenCalledWith(saved.graph.viewport);
    expect(flow.fitView).not.toHaveBeenCalled();
  });

  it("restores explicitly imported coordinates without laying out the stale pre-import nodes", async () => {
    const report = roadmap();
    render(<PaperMapApp roadmap={report} />);
    measure();
    const saved = createStudyState(report.research_context!);
    saved.graph.positions.b = { x: -193, y: 417 };
    saved.graph.selected = "b";
    saved.graph.viewport = { x: 12, y: 34, zoom: 0.75 };
    const file = new File([JSON.stringify(saved)], "study.json", { type: "application/json" });
    Object.defineProperty(file, "text", { value: () => Promise.resolve(JSON.stringify(saved)) });
    await act(async () => fireEvent.change(document.querySelector('input[type="file"]')!, { target: { files: [file] } }));
    measure();
    expect(positions().b).toEqual(saved.graph.positions.b);
    expect(currentFlow().nodes.find(n => n.id === "b")?.selected).toBe(true);
    expect(flow.setViewport).toHaveBeenLastCalledWith(saved.graph.viewport);
    expect(flow.fitView).toHaveBeenCalledTimes(1);
  });

  it("retains shared owners through cyclic descendants without double counting them", () => {
    const nodes = mapState.createMapNodes(rawNodes);
    const edges = [...rawEdges, { from: "child", to: "shared" }];
    const owners = mapState.branchOwners(nodes, edges);
    expect(owners.get("shared")).toEqual(["a", "b"]);
    expect(owners.get("child")).toEqual(["a", "b"]);
    expect(mapState.projectMap(nodes, edges, ["b"], "child").nodes.find(n => n.id === "child")?.hidden).toBe(false);
  });

  it("places newly measured branches near their owner without moving existing nodes across consecutive toggles", () => {
    render(<PaperMapApp roadmap={roadmap()} />);
    measure();
    const corePositions = positions();
    fireEvent.click(within(screen.getByTestId("node-a")).getByRole("button"));
    measure({ shared: 370, child: 260 });
    const open = currentFlow().nodes.filter(n => !n.hidden);
    for (let i = 0; i < open.length; i++) for (let j = i + 1; j < open.length; j++)
      expect(overlaps(open[i], open[j])).toBe(false);
    for (const id of ["a", "b", "c", "d"]) expect(positions()[id]).toEqual(corePositions[id]);
    drag("shared", { x: -270, y: 530 });
    const stable = positions();
    for (let i = 0; i < 20; i++) {
      fireEvent.click(within(screen.getByTestId("node-a")).getByRole("button"));
      expect(positions()).toEqual(stable);
    }
    expect(flow.fitView).toHaveBeenCalledTimes(1);
  });

  it("keeps shared descendants and their selection visible while another owner remains expanded", () => {
    render(<PaperMapApp roadmap={roadmap()} />);
    measure();
    fireEvent.click(within(screen.getByTestId("node-a")).getByRole("button"));
    fireEvent.click(within(screen.getByTestId("node-b")).getByRole("button"));
    measure({ shared: 210, child: 180 });
    fireEvent.click(screen.getByTestId("node-child"));
    fireEvent.click(within(screen.getByTestId("node-a")).getByRole("button"));
    expect(currentFlow().nodes.find(n => n.id === "child")).toMatchObject({ hidden: false, selected: true });
    expect(currentFlow().nodes.find(n => n.id === "shared")).toMatchObject({ hidden: false });
    fireEvent.click(within(screen.getByTestId("node-b")).getByRole("button"));
    expect(currentFlow().nodes.find(n => n.id === "child")?.hidden).toBe(true);
    expect(currentFlow().nodes.find(n => n.id === "b")?.selected).toBe(true);
  });

  it("highlights neighboring nodes and edges but leaves unrelated core nodes visible", () => {
    const nodes = mapState.createMapNodes(rawNodes);
    const projection = mapState.projectMap(nodes, rawEdges, [], "a");
    expect(projection.nodes.find(n => n.id === "b")?.className).toContain("node-neighbor");
    expect(projection.nodes.find(n => n.id === "d")).toMatchObject({ hidden: false, className: "node-dim" });
    expect(projection.edges.find(e => e.source === "a" && e.target === "b")?.className).toContain("active");
  });

  it("fits only currently visible nodes and remeasures on explicit reset without forcing a later viewport change", () => {
    render(<PaperMapApp roadmap={roadmap()} />);
    measure();
    fireEvent.click(screen.getAllByRole("button", { name: "Fit view" })[0]);
    expect(flow.fitView).toHaveBeenLastCalledWith(expect.objectContaining({ nodes: [
      { id: "a" }, { id: "b" }, { id: "c" }, { id: "d" },
    ], includeHiddenNodes: false }));
    fireEvent.click(within(screen.getByTestId("node-a")).getByRole("button"));
    measure({ shared: 210, child: 180 });
    fireEvent.click(screen.getAllByRole("button", { name: "Fit view" })[0]);
    expect(flow.fitView).toHaveBeenLastCalledWith(expect.objectContaining({ nodes: rawNodes.map(n => ({ id: n.id })) }));
    drag("d", { x: 18, y: 19 });
    fireEvent.click(screen.getByRole("button", { name: "Reset layout" }));
    measure({ a: 410, b: 170, c: 230, d: 180, shared: 210, child: 180 });
    expect(positions().d.y).toBeGreaterThan(positions().a.y + 410);
    const fits = flow.fitView.mock.calls.length;
    fireEvent.click(screen.getByTestId("node-c"));
    expect(flow.fitView).toHaveBeenCalledTimes(fits);
  });
});
