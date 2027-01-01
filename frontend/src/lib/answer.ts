export type AnswerPart = { type: "text"; text: string; bold: boolean } | { type: "citation"; numbers: number[] };

// The same forms as the backend accepts (app/services/citations.py): [Chunk 2],
// [Chunk 1, Chunk 3], [chunk 1, 3], [Chunk 2 | Page 4], the 【】 some models use, and
// a marker copied with its code: 【05662e005d5b6c30 Chunk 2】.
const CITATION = /([ \t]*)[[【]\s*(?:[0-9a-f]{16}\s+)?chunks?\s+(\d+(?:\s*(?:,|and|&)\s*(?:chunk\s+)?\d+)*)\s*(?:\|[^\]】]*)?[\]】]/gi;
const BOLD = /\*\*(?=\S)(.+?)(?<=\S)\*\*/g;

function splitCitations(text: string, bold: boolean): AnswerPart[] {
  const parts: AnswerPart[] = [];
  let end = 0;
  for (const match of text.matchAll(CITATION)) {
    if (match.index > end) parts.push({ type: "text", text: text.slice(end, match.index), bold });
    parts.push({ type: "citation", numbers: (match[2].match(/\d+/g) ?? []).map(Number) });
    end = match.index + match[0].length;
  }
  if (end < text.length) parts.push({ type: "text", text: text.slice(end), bold });
  return parts;
}

/** Splits a model's answer into text, **bold** text and citations. Everything else stays as it is. */
export function parseAnswer(answer: string): AnswerPart[] {
  const parts: AnswerPart[] = [];
  let end = 0;
  for (const match of answer.matchAll(BOLD)) {
    parts.push(...splitCitations(answer.slice(end, match.index), false), ...splitCitations(match[1], true));
    end = match.index + match[0].length;
  }
  return [...parts, ...splitCitations(answer.slice(end), false)];
}

/** The DOM id of a source, so that a citation can jump to it. */
export function sourceElementId(listId: string, number: number): string {
  return `${listId}-source-${number}`;
}
