import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PaperMapApp } from "../PaperMapApp";
import { PaperLensApp } from "../PaperLensApp";
import { RoadmapApp } from "../RoadmapApp";
import type { Roadmap } from "../types";
import { readingBlocks, sharedReadingBlocks } from "./readingPresentation";

const paper: Roadmap = {
  title: "A paper with a concrete method", profile: { output_language: "zh-CN" },
  paper_map: { nodes: [{ id: "method", kind: "methodology", label: "Compare action preconditions", plain_explanation: "Check which actions are legal." }], edges: [] },
  paper_lens: { segments: [
    { id: "a", original_text: "First original paragraph.", section_title: "方法", section_kind: "method" },
    { id: "b", original_text: "Second original paragraph.", section_title: "方法", section_kind: "method" },
  ], inline_explanations: [
    { segment_id: "a", plain_meaning: "这段讨论动作合法性。", why_it_matters: "这段讨论动作合法性。", method_note: "逐步检查前置条件。" },
    { segment_id: "b", plain_meaning: "这段讨论实验设计。", why_it_matters: "对照组检验增益来源。" },
  ], reading_recommendations: [{ section_title: "方法", summary: "本节的补充阅读", resources: [{ title: "Local guide", local_href: "bundle/guide.pdf" }] }] },
};

afterEach(() => { cleanup(); localStorage.clear(); history.replaceState(null, "", location.pathname); vi.unstubAllGlobals(); });

describe("content-first report presentation", () => {
  it("deduplicates prose without conflating scientific numbers or operators", () => {
    expect(readingBlocks({ plain_meaning: "核心意思：成功率为 9.5%。", why_it_matters: "成功率为 9.5%", method_note: "成功率为 95%。" })).toHaveLength(2);
    expect(readingBlocks({ plain_meaning: "a < b", method_note: "a > b" })).toHaveLength(2);
    expect(readingBlocks({ plain_meaning: "Power: 10 mW", method_note: "Power: 10 MW" })).toHaveLength(2);
    expect(readingBlocks({ plain_meaning: "x2", method_note: "x²" })).toHaveLength(2);
    expect(readingBlocks({ plain_meaning: "The number of permutations is n!", method_note: "The number of permutations is n" })).toHaveLength(2);
  });

  it("does not promote distinct scientific units to shared section explanations", () => {
    const paragraphs = [{ id: "one", section_kind: "method" }, { id: "two", section_kind: "method" }];
    expect(sharedReadingBlocks(paragraphs, [{ segment_id: "one", method_note: "Power: 10 mW" },
      { segment_id: "two", method_note: "Power: 10 MW" }]).get("method:")).toEqual([]);
    expect(sharedReadingBlocks(paragraphs, [{ segment_id: "one", plain_meaning: "The number of permutations is n!" },
      { segment_id: "two", plain_meaning: "The number of permutations is n" }]).get("method:")).toEqual([]);
  });

  it("includes task and task-claim anchor sources in the current materials", () => {
    history.replaceState(null, "", "#task");
    render(<RoadmapApp roadmap={{ profile: { output_language: "en" }, study_tasks: [{ id: "task", title: "Independent task", anchor_ids: ["a"], claim_ids: ["c"] }],
      research_context: { schema_version: 1, bundle_id: "task-materials", snapshot_id: "one", learning_steps: [], relations: [],
        sources: [{ id: "s1", kind: "paper", fingerprint: "direct", title: "Direct", local_href: "bundle/direct.pdf" }, { id: "s2", kind: "paper", fingerprint: "claim", title: "Claim source", local_href: "bundle/claim.pdf" }],
        anchors: [{ id: "a", source_id: "s1", snippet: "Direct evidence", locator: {}, locator_status: "valid" }, { id: "b", source_id: "s2", snippet: "Claim evidence", locator: {}, locator_status: "valid" }],
        claims: [{ id: "c", kind: "method", statement: "A claim", anchor_ids: ["b"], evidence_status: "located" }] } }} />);
    const links = document.querySelectorAll(".required-resource-list a");
    expect(Array.from(links).map(link => link.getAttribute("href"))).toEqual(["bundle/direct.pdf", "bundle/claim.pdf"]);
  });

  it("closes a narrow context drawer when navigating to shared section prose", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("1279"), addEventListener() {}, removeEventListener() {} }));
    const common = structuredClone(paper);
    common.paper_lens!.inline_explanations![1].method_note = "逐步检查前置条件。";
    render(<PaperLensApp roadmap={common} />);
    fireEvent.click(screen.getByRole("button", { name: "选择段落 1" }));
    expect(document.querySelector("dialog")).toHaveAttribute("open");
    fireEvent.click(screen.getByRole("link", { name: "本节共同说明" }));
    await new Promise(resolve => setTimeout(resolve, 30));
    expect(document.querySelector("dialog")).not.toHaveAttribute("open");
    expect(document.querySelector("#shared-b")).toHaveAttribute("open");
    expect(document.activeElement).toBe(document.querySelector("#shared-b summary"));
  });

  it("moves only identical repeated explanations within the same section into shared context", () => {
    const paragraphs = [
      { id: "one", section_kind: "method", section_title: "Methods", original_text: "One" },
      { id: "two", section_kind: "method", section_title: "Methods", original_text: "Two" },
      { id: "three", section_kind: "result", section_title: "Results", original_text: "Three" },
    ];
    const common = sharedReadingBlocks(paragraphs, [
      { segment_id: "one", plain_meaning: "Specific meaning one", method_note: "Shared method" },
      { segment_id: "two", plain_meaning: "Specific meaning two", method_note: "Shared method" },
      { segment_id: "three", method_note: "Shared method" },
    ]);
    expect(common.get("method:Methods")).toEqual([{ key: "methodUnderstanding", text: "Shared method" }]);
    expect(common.get("result:Results")).toEqual([]);
  });
  it("starts the graph with both rails closed and a compact header", () => {
    render(<PaperMapApp roadmap={paper} />);
    expect(document.querySelector(".workbench")).toHaveAttribute("data-left-open", "false");
    expect(document.querySelector(".workbench")).toHaveAttribute("data-right-open", "false");
    expect(document.querySelector(".header-bar")).toBeInTheDocument();
    expect(document.querySelector(".header-bottom")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "展开上下文" }));
    expect(document.querySelector(".workbench")).toHaveAttribute("data-right-open", "true");
  });

  it("does not apply old panel preferences to the new default layout", () => {
    localStorage.setItem("fields-study-flow:panels:legacy", JSON.stringify({ left: 20, center: 50, right: 30 }));
    render(<PaperMapApp roadmap={paper} />);
    expect(document.querySelector(".workbench")).toHaveAttribute("data-left-open", "false");
    expect(localStorage.getItem("fields-study-flow:panels:legacy")).not.toBeNull();
  });

  it("shows reading explanations once and recommends resources only at the section end", () => {
    render(<PaperLensApp roadmap={paper} />);
    expect(document.querySelector(".workbench")).toHaveAttribute("data-left-open", "false");
    expect(document.querySelector(".workbench")).toHaveAttribute("data-right-open", "true");
    expect(screen.getAllByText("这段讨论动作合法性。")).toHaveLength(1);
    expect(screen.getByText("核心意思")).toBeInTheDocument();
    const recommendations = document.querySelectorAll(".section-recommendations");
    expect(recommendations).toHaveLength(1);
    expect(recommendations[0].closest(".reading-unit")?.querySelector("article")).toHaveAttribute("id", "segment-b");
    expect(recommendations[0]).not.toHaveAttribute("open");
    expect(document.querySelector(".context-panel .section-recommendations")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "选择段落 2" }));
    expect(screen.queryByText("这段讨论动作合法性。")).not.toBeInTheDocument();
    expect(screen.getByText("这段讨论实验设计。")).toBeInTheDocument();
  });
});
