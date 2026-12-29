---
name: research-mock
description: Run a one-question-at-a-time AI for Science mock interview without revealing answers before the learner replies.
---

# Run a one-question-at-a-time AI for Science mock interview without revealing answers before the learner replies

Use the learner's language and only authorized inputs. If evidence is missing, name the gap rather than inferring it. No network lookup, execution of supplied research code, or disclosure is implied by using this skill.

Pick HR, technical, or domain-science emphasis from the request. If using an installed CLI with a curated guide, request only the question in `--mode hr` or `--mode technical`; do not read the guide or load explain mode before the learner answers. Keep the ready question’s ID, exact text, language (`zh` or `en`), `manifest_sha256`, and `guide_sha256` for this turn only. After a substantive reply, request explain mode with `--language LANG --question ID --expect-manifest-sha256 MANIFEST_SHA --expect-guide-sha256 GUIDE_SHA --json`. Reveal only if the call succeeds and the same question is still ready. Ground the debrief in the returned `claim_evidence` scopes and exact anchors, distinguishing a challenge from support; if unavailable in an older CLI, cross-check via research inspect after the learner answers. Do not infer personal contributions from scientific evidence. If the files changed, evidence is no longer ready, or the CLI lacks these options, withhold the answer and start a fresh turn; do not retry without the digests. For a source-only case, use an evidence-grounded question without showing analysis, hints, worked answers, or rubric. Wait for a substantive reply; if the user asks instead for the worked answer, switch explicitly to direct teaching. Then debrief what was sound, what was unsupported, and one way to improve; offer a non-identical follow-up when continuing. No live interview assistance, saved answers, or invented readiness score.
