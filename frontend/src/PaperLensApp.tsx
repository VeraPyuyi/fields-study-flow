import { useCallback, useEffect, useMemo, useState } from "react";
import { FileText, Focus, GitFork } from "lucide-react";
import { Empty, ResourceButton } from "./shared";
import type { PaperLensSegment, Roadmap } from "./types";
import { targetPaperLink } from "./data";
import { WorkbenchProvider, useWorkbench } from "./workbench/WorkbenchProvider";
import { WorkbenchLayout } from "./workbench/WorkbenchLayout";
import { ContextPanel, DetailBlock } from "./workbench/ContextPanel";
import { bindParagraph } from "./workbench/paragraphBinding";
import { normalizedExplanation, readingBlocks, readingSectionKey, sharedReadingBlocks } from "./workbench/readingPresentation";
import { domainLabel } from "./workbench/domainLabels";

export function PaperLensApp({ roadmap }: { roadmap: Roadmap }) {
  return <WorkbenchProvider roadmap={roadmap}><PaperLensWorkbench /></WorkbenchProvider>;
}
function PaperLensWorkbench() {
  const { roadmap, context, study, t, showContext, dismissContextDrawer, pageHref, language } = useWorkbench();
  const lens = roadmap.paper_lens || {};
  const segments = useMemo(() => lens.segments || [], [lens.segments]);
  const explanations = useMemo(() => lens.inline_explanations || [], [lens.inline_explanations]);
  function segmentFromHash() {
    let id = ""; try { id = decodeURIComponent(location.hash.slice(1)); } catch { return undefined; }
    return segments.find(s => `segment-${s.id}` === id || s.id === id)
      || segments.find(s => explanations.some(e => e.segment_id === s.id && (e.detail_anchor === id || e.id === id)));
  }
  const [activeId, setActiveId] = useState(() => segmentFromHash()?.id || study.state.selection.segmentId || segments[0]?.id || "");
  const active = segments.find(s => s.id === activeId) || segments[0];
  const explanation = explanations.find(e => e.segment_id === active?.id);
  const binding = bindParagraph(context, active);
  const claim = binding.claim;
  const selectParagraph = useCallback((segment: PaperLensSegment, reveal = true) => {
    const binding = bindParagraph(context, segment);
    const related = binding.claim;
    const step = context.learning_steps.find(s => s.claim_ids.includes(related?.id || segment.id));
    setActiveId(segment.id);
    study.select({ segmentId: segment.id, claimId: related?.id, anchorId: binding.anchorIds[0] || related?.anchor_ids[0], stepId: step?.id, taskId: undefined });
    history.replaceState(null, "", `#segment-${encodeURIComponent(segment.id)}`);
    if (reveal) showContext();
  }, [context, study.select, showContext]);
  useEffect(() => {
    function onHash() {
      let hash = ""; try { hash = decodeURIComponent(location.hash.slice(1)); } catch { return; }
      const segment = segments.find(s => `segment-${s.id}` === hash || s.id === hash)
        || segments.find(s => explanations.some(e => e.segment_id === s.id && (e.detail_anchor === hash || e.id === hash)));
      if (segment) {
        selectParagraph(segment, false);
        document.getElementById(`segment-${segment.id}`)?.scrollIntoView?.({ block: "nearest", behavior: "instant" });
      }
    }
    onHash();
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [segments, explanations, selectParagraph]);
  useEffect(() => {
    const selected = study.state.selection;
    if (selected.segmentId && segments.some(s => s.id === selected.segmentId) && selected.segmentId !== activeId) {
      setActiveId(selected.segmentId);
    } else if (selected.claimId) {
      const related = context.claims.find(c => c.id === selected.claimId);
      const segment = related ? segments.find(s => bindParagraph(context, s).claim?.id === related.id) : undefined;
      if (segment && segment.id !== activeId) setActiveId(segment.id);
    }
  }, [study.state.selection, context, segments, activeId]);
  const sections = segments.filter((segment, index) => segments.findIndex(item => readingSectionKey(item) === readingSectionKey(segment)) === index);
  const shared = useMemo(() => sharedReadingBlocks(segments, explanations), [segments, explanations]);
  const common = active ? shared.get(readingSectionKey(active)) || [] : [];
  const blocks = readingBlocks(explanation, claim?.statement).filter(block => !common.some(item => normalizedExplanation(item.text) === normalizedExplanation(block.text)));
  const sectionSegments = active ? segments.filter(item => readingSectionKey(item) === readingSectionKey(active)) : [];
  const sectionEnd = sectionSegments[sectionSegments.length - 1];
  const target = targetPaperLink(roadmap);
  return <WorkbenchLayout page="paper_lens" actions={<>
    {target && <ResourceButton item={target} label={t("openSource")} />}
    {lens.latex_export?.pdf_file && <ResourceButton item={{ local_href: lens.latex_export.pdf_file }} label={t("pdf")} />}
    {lens.latex_export?.tex_file && <ResourceButton item={{ local_href: lens.latex_export.tex_file }} label={t("tex")} />}
  </>} context={<ContextPanel title={active?.section_title || active?.section_kind} claimId={claim?.id || null} anchorIds={binding.anchorIds} includeStudyAnchors={false}
    evidence={claim?.anchor_ids.length ? [] : explanation?.evidence_refs}>
    <div className="reading-position">{t("paragraph")} {segments.indexOf(active!) + 1} / {segments.length}</div>
    {blocks.map(block => <DetailBlock key={block.key} title={t(block.key)} text={block.text} />)}
    {!blocks.length && <Empty>{t("noSpecificExplanation")}</Empty>}
    {common.length > 0 && <a className="shared-reading-link" href={`#shared-${encodeURIComponent(sectionEnd!.id)}`} onClick={event => {
      event.preventDefault();
      const detail = document.getElementById(`shared-${sectionEnd?.id}`) as HTMLDetailsElement | null;
      if (detail) {
        detail.open = true;
        dismissContextDrawer(detail.id);
        requestAnimationFrame(() => {
          if (!document.querySelector("dialog")?.open) {
            detail.scrollIntoView?.({ block: "nearest" });
            detail.querySelector("summary")?.focus({ preventScroll: true });
          }
        });
      }
    }}>{t("sectionExplanation")}</a>}
  </ContextPanel>}>
    <div className="reading-workspace">
      <nav className="section-strip" aria-label={t("sections")}>{sections.map(s => <a key={s.id} href={`#segment-${encodeURIComponent(s.id)}`}
        aria-current={active && readingSectionKey(active) === readingSectionKey(s) ? "location" : undefined}>{s.section_title || domainLabel(s.section_kind || "paragraph", language)}</a>)}</nav>
      <div className="paragraph-stream">
        {segments.length ? segments.map((segment, index) => {
          const endOfSection = !segments.slice(index + 1).some(item => readingSectionKey(item) === readingSectionKey(segment));
          const endOfTitle = !segments.slice(index + 1).some(item => item.section_title === segment.section_title);
          const common = shared.get(readingSectionKey(segment)) || [];
          const recommendations = endOfTitle ? (lens.reading_recommendations || []).filter(item => item.section_title === segment.section_title) : [];
          return <div className="reading-unit" key={segment.id}><article id={`segment-${segment.id}`}
          className={`paragraph-card ${active?.id === segment.id ? "active" : ""}`} data-section-kind={segment.section_kind}>
          <div className="paragraph-heading"><span><FileText size={14} />{index === 0 || readingSectionKey(segments[index - 1]) !== readingSectionKey(segment) ? segment.section_title || domainLabel(segment.section_kind || "paragraph", language) : `${t("paragraph")} ${index + 1}`}</span>
            <button type="button" className="paragraph-select" aria-label={`${t("selectParagraph")} ${index + 1}`} title={`${t("selectParagraph")} ${index + 1}`}
              aria-pressed={active?.id === segment.id} onClick={() => selectParagraph(segment)}><Focus size={16} /><span>{index + 1}</span></button>
          </div>
          <p className="original-paragraph">{segment.original_text}</p>
        </article>
        {endOfSection && common.length > 0 && <details className="section-shared-explanation" id={`shared-${segment.id}`}><summary>{t("sectionExplanation")}</summary>{common.map(block => <DetailBlock key={block.key} title={t(block.key)} text={block.text} />)}</details>}
        {recommendations.length > 0 && <details className="section-recommendations"><summary>{t("recommended")}</summary>{recommendations.map((item, i) => <div key={i}><p>{item.summary}</p>{(item.resources || []).map((resource, j) => <ResourceButton key={j} item={resource} />)}</div>)}</details>}
        </div>; }) : <Empty>{t("noParagraphs")}</Empty>}
      </div>
      {claim && !roadmap.paper_map_disabled && <a className="reading-graph-link" href={pageHref("paper_map.html", claim.id)}><GitFork size={15} />{t("graph")}</a>}
    </div>
  </WorkbenchLayout>;
}
