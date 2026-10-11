import { useEffect, useRef, useState, type ReactNode } from "react";
import { AlertTriangle, BookOpen, Download, FileText, GitFork, ListChecks, PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen, Upload, X } from "lucide-react";
import { Group, Panel, Separator, usePanelRef } from "react-resizable-panels";
import type { ReportKind } from "../types";
import { targetPaperTitle, reportHeadingTitle } from "../data";
import { useWorkbench } from "./WorkbenchProvider";
import { LearningRail } from "./LearningRail";
import type { Language } from "./messages";

export function useNarrowViewport(query = "(max-width: 1279px)") {
  const [match, setMatch] = useState(() => typeof matchMedia === "function" && matchMedia(query).matches);
  useEffect(() => {
    if (typeof matchMedia !== "function") return;
    const media = matchMedia(query);
    const update = () => setMatch(media.matches);
    media.addEventListener("change", update);
    update();
    return () => media.removeEventListener("change", update);
  }, [query]);
  return match;
}
export function IconButton({ label, children, onClick, pressed }: { label: string; children: ReactNode; onClick: () => void; pressed?: boolean }) {
  return <button type="button" className="icon-button" title={label} aria-label={label} aria-pressed={pressed} onClick={onClick}>{children}</button>;
}

export function WorkbenchLayout({ page, children, context, actions }: { page: ReportKind; children: ReactNode; context: ReactNode; actions?: ReactNode }) {
  const { roadmap, context: research, study, t, language, setLanguage, pageHref, contextRequest, contextDismissRequest, contextDismissTarget } = useWorkbench();
  const narrow = useNarrowViewport();
  const mobile = useNarrowViewport("(max-width: 767px)");
  const left = usePanelRef();
  const right = usePanelRef();
  const [drawer, setDrawer] = useState<"left" | "right" | null>(null);
  const [notice, setNotice] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const handledContextRequest = useRef(0);
  const handledDismissRequest = useRef(0);
  const pendingDrawerFocus = useRef("");
  const previousNarrow = useRef(narrow);
  const layoutKey = `fields-study-flow:panels:v2:${research.bundle_id}:${page}`;
  const [savedLayout] = useState(() => { try { const value = JSON.parse(localStorage.getItem(layoutKey) || "null");
    return value && [value.left, value.right, value.center].every(v => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 100)
      && Math.abs(value.left + value.right + value.center - 100) < 1 ? value as Record<string, number> : undefined;
  } catch { return undefined; } });
  const [leftOpen, setLeftOpen] = useState(!narrow && !!savedLayout?.left);
  const [rightOpen, setRightOpen] = useState(!narrow && (savedLayout ? savedLayout.right > 0 : page === "paper_lens"));
  const desktopOpen = useRef({ left: leftOpen, right: rightOpen });
  useEffect(() => {
    if (narrow) { left.current?.collapse(); right.current?.collapse(); setLeftOpen(false); setRightOpen(false); }
    else if (previousNarrow.current) {
      if (desktopOpen.current.left) left.current?.expand(); else left.current?.collapse();
      if (desktopOpen.current.right) right.current?.expand(); else right.current?.collapse();
      setLeftOpen(desktopOpen.current.left); setRightOpen(desktopOpen.current.right); setDrawer(null);
    }
    previousNarrow.current = narrow;
  }, [narrow, left, right]);
  useEffect(() => {
    if (!contextRequest || contextRequest === handledContextRequest.current) return;
    handledContextRequest.current = contextRequest;
    if (narrow) setDrawer("right"); else { right.current?.expand(); setRightOpen(true); desktopOpen.current.right = true; }
  }, [contextRequest, narrow, right]);
  useEffect(() => {
    if (!contextDismissRequest || contextDismissRequest === handledDismissRequest.current) return;
    handledDismissRequest.current = contextDismissRequest;
    if (narrow) {
      pendingDrawerFocus.current = dialog.current?.open ? contextDismissTarget : "";
      setDrawer(null);
    }
  }, [contextDismissRequest, contextDismissTarget, narrow]);
  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    if (drawer && !node.open) {
      if (typeof node.showModal === "function") node.showModal(); else node.setAttribute("open", "");
    } else if (!drawer && node.open) {
      if (typeof node.close === "function") node.close(); else node.removeAttribute("open");
      const target = pendingDrawerFocus.current ? document.getElementById(pendingDrawerFocus.current) : null;
      pendingDrawerFocus.current = "";
      if (target) {
        target.scrollIntoView?.({ block: "nearest" });
        target.querySelector("summary")?.focus({ preventScroll: true });
      }
    }
  }, [drawer]);
  function toggleRail(side: "left" | "right") {
    if (narrow) { setDrawer(drawer === side ? null : side); return; }
    const panel = side === "left" ? left.current : right.current;
    const open = side === "left" ? leftOpen : rightOpen;
    if (open) panel?.collapse(); else panel?.expand();
    desktopOpen.current[side] = !open;
    if (side === "left") setLeftOpen(!open); else setRightOpen(!open);
  }
  async function importFile(file?: File) {
    if (!file) return;
    try { if (file.size > 10_000_000) throw new Error("Too large"); study.importState(await file.text()); setNotice(t("imported")); }
    catch { setNotice(t("importFailed")); }
    if (input.current) input.current.value = "";
  }
  function exportFile() {
    try {
      const url = URL.createObjectURL(new Blob([study.exportState()], { type: "application/json" }));
      const a = document.createElement("a"); a.href = url; a.download = "study_state.json"; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch { setNotice(t("exportFailed")); }
  }
  const title = reportHeadingTitle(roadmap, targetPaperTitle(roadmap) || roadmap.title || "Study Flow");
  const coverage = research.coverage;
  const limited = coverage?.truncated === true || (Array.isArray(coverage?.truncated) && coverage.truncated.length > 0) || coverage?.input_analysis?.some(a => a.limit_reached)
    || coverage?.skipped?.some(s => /limit|truncat|cap/i.test(s.reason || ""));
  return <main className={`workbench workbench-${page}`} data-page={page} data-left-open={leftOpen} data-right-open={rightOpen} lang={language === "en" ? "en" : "zh-CN"}>
    <header className="workbench-header" onKeyDown={event => {
      if (event.key === "Escape") {
        const details = (event.target as HTMLElement).closest("details");
        if (details?.open) { details.open = false; details.querySelector("summary")?.focus(); event.stopPropagation(); }
      }
    }}>
      <div className="header-bar"><a className="wordmark" href={pageHref(roadmap.paper_map_disabled ? "roadmap.html" : "paper_map.html")} aria-label="fields-study-flow"><GitFork size={20} /><span>Study Flow</span></a><h1 title={targetPaperTitle(roadmap) || title}>{title}</h1>
        <nav className="page-tabs" aria-label={t("reportViews")}>{([
          ["paper_map", "paper_map.html", "graph", GitFork], ["paper_lens", "paper_lens.html", "reading", BookOpen], ["roadmap", "roadmap.html", "learning", ListChecks],
        ] as const).filter(([kind]) => kind === "roadmap" || !roadmap[`${kind}_disabled`]).map(([kind, file, key, Icon]) => <a key={kind} aria-current={page === kind ? "page" : undefined} href={pageHref(file, kind === "paper_map" ? study.state.selection.claimId : kind === "paper_lens" && study.state.selection.segmentId ? `segment-${study.state.selection.segmentId}` : kind === "roadmap" ? study.state.selection.stepId : "")}><Icon size={16} />{t(key)}</a>)}</nav>
        <div className="header-tools">
          <details className="header-menu paper-info"><summary title={t("paperInfo")} aria-label={t("paperInfo")}><FileText size={18} /></summary>
            <div className="header-menu-body"><h2>{t("paperInfo")}</h2><p className="full-paper-title">{targetPaperTitle(roadmap) || title}</p><div className="page-actions">{actions}</div>{mobile && <div className="mobile-record-tools"><IconButton label={t("import")} onClick={() => input.current?.click()}><Upload size={17} /></IconButton><IconButton label={t("export")} onClick={exportFile}><Download size={17} /></IconButton></div>}</div>
          </details>
          {limited && <details className="header-menu coverage-notice"><summary title={t("coverageLimit")} aria-label={t("coverageDetails")}><AlertTriangle size={17} /><span>{t("coverageShort")}</span></summary><div className="header-menu-body" role="status"><h2>{t("coverageDetails")}</h2><p>{t("coverageLimit")}</p></div></details>}
          {study.temporary && <span className="session-badge" title={t("temporary")}>{t("temporary")}</span>}
          <select aria-label={t("language")} value={language} onChange={e => setLanguage(e.target.value as Language)}><option value="zh-CN">中文</option><option value="en">English</option><option value="bilingual">双语</option></select>
          <span className="desktop-record-tools" hidden={mobile}><IconButton label={t("import")} onClick={() => input.current?.click()}><Upload size={17} /></IconButton>
          <IconButton label={t("export")} onClick={exportFile}><Download size={17} /></IconButton></span>
          <input ref={input} type="file" accept=".json,application/json" hidden onChange={e => void importFile(e.target.files?.[0])} />
          <span className="tool-divider" />
          <IconButton label={leftOpen && !narrow ? t("closeSteps") : t("openSteps")} onClick={() => toggleRail("left")} pressed={narrow ? drawer === "left" : leftOpen}>{leftOpen && !narrow ? <PanelLeftClose size={18} /> : <PanelLeftOpen size={18} />}</IconButton>
          <IconButton label={rightOpen && !narrow ? t("closeContext") : t("openContext")} onClick={() => toggleRail("right")} pressed={narrow ? drawer === "right" : rightOpen}>{rightOpen && !narrow ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />}</IconButton>
        </div>
      </div>
    </header>
    {notice && <div className="notice" role="status">{notice}<IconButton label={t("close")} onClick={() => setNotice("")}><X size={14} /></IconButton></div>}
    <Group id="research-workspace" className="workspace-group" orientation="horizontal" defaultLayout={narrow ? undefined : savedLayout}
      onLayoutChanged={layout => { if (!narrow) try { localStorage.setItem(layoutKey, JSON.stringify(layout)); } catch { /* Panels still resize in temporary sessions. */ } }}>
      <Panel id="left" panelRef={left} defaultSize={leftOpen ? "248px" : "0px"} minSize="200px" maxSize="320px" collapsedSize="0px" collapsible onResize={size => { if (!narrow) { setLeftOpen(size.asPercentage > 0); desktopOpen.current.left = size.asPercentage > 0; } }}>
        {!narrow && <div className="rail-scroll" hidden={!leftOpen}><LearningRail /></div>}
      </Panel>
      <Separator className={`resize-separator ${!leftOpen ? "collapsed" : ""}`} aria-label={t("resize")} />
      <Panel id="center" minSize={narrow ? "100%" : "360px"}><div className="center-surface">{children}</div></Panel>
      <Separator className={`resize-separator ${!rightOpen ? "collapsed" : ""}`} aria-label={t("resize")} />
      <Panel id="right" panelRef={right} defaultSize={rightOpen ? "400px" : "0px"} minSize="320px" maxSize="560px" collapsedSize="0px" collapsible onResize={size => { if (!narrow) { setRightOpen(size.asPercentage > 0); desktopOpen.current.right = size.asPercentage > 0; } }}>
        {!narrow && <aside className="context-rail rail-scroll" hidden={!rightOpen} aria-label={t("context")}>{context}</aside>}
      </Panel>
    </Group>
    <dialog ref={dialog} className={`rail-drawer ${drawer === "left" ? "drawer-left" : ""}`} aria-label={drawer === "left" ? t("steps") : t("context")}
      onCancel={() => setDrawer(null)} onClick={e => { if (e.target === e.currentTarget) setDrawer(null); }}>
      <div className="drawer-header"><h2>{drawer === "left" ? t("steps") : t("context")}</h2><IconButton label={t("close")} onClick={() => setDrawer(null)}><X size={18} /></IconButton></div>
      <div className="drawer-body">{drawer === "left" ? <LearningRail /> : drawer === "right" ? context : null}</div>
    </dialog>
  </main>;
}
