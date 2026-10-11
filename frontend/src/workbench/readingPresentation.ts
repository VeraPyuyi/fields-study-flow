import type { PaperLensSegment } from "../types";
import type { MessageKey } from "./messages";

type Explanation = { segment_id?: string; plain_meaning?: string; why_it_matters?: string; method_note?: string };
export type ReadingBlock = { key: MessageKey; text: string };

export function readingSectionKey(segment: PaperLensSegment) {
  return `${segment.section_kind || ""}:${segment.section_title || ""}`;
}
export function normalizedExplanation(text: string) {
  return text.normalize("NFC").replace(/\s+/gu, " ").trim().replace(/[。.]+$/u, "");
}
export function readingBlocks(explanation?: Explanation, fallback?: string): ReadingBlock[] {
  const seen = new Set<string>();
  return ([
    ["coreMeaning", explanation?.plain_meaning || fallback],
    ["paperRole", explanation?.why_it_matters],
    ["methodUnderstanding", explanation?.method_note],
  ] as const).flatMap(([key, original]) => {
    const text = (original || "").replace(/^(?:这[句段]话?在说什么|核心意思|为什么重要|论文作用|方法怎么理解|方法理解)\s*[:：]\s*/u, "").trim();
    const identity = normalizedExplanation(text);
    if (!identity || seen.has(identity)) return [];
    seen.add(identity);
    return [{ key, text }];
  });
}
// Shared prose is shown once per section, never masquerading as a paragraph-specific explanation.
export function sharedReadingBlocks(segments: PaperLensSegment[], explanations: Explanation[]) {
  const groups = new Map<string, Map<string, { block: ReadingBlock; segments: Set<string> }>>();
  segments.forEach(segment => {
    const key = readingSectionKey(segment);
    const group = groups.get(key) || new Map();
    readingBlocks(explanations.find(item => item.segment_id === segment.id)).forEach(block => {
      const identity = normalizedExplanation(block.text);
      const entry = group.get(identity) || { block, segments: new Set<string>() };
      entry.segments.add(segment.id); group.set(identity, entry);
    });
    groups.set(key, group);
  });
  return new Map([...groups].map(([key, group]) => [key, [...group.values()].filter(item => item.segments.size > 1).map(item => item.block)]));
}
