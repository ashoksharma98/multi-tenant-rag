import { expect, test } from "vitest";
import { parseAnswer } from "./answer";

const text = (t: string, bold = false) => ({ type: "text", text: t, bold });
const cite = (...numbers: number[]) => ({ type: "citation", numbers });

test.each([
  ["Plain.", [text("Plain.")]],
  ["Thirty days [Chunk 1].", [text("Thirty days"), cite(1), text(".")]],
  ["A【Chunk 2】 B [chunk 1, 3]", [text("A"), cite(2), text(" B"), cite(1, 3)]],
  ["A [Chunk 1, Chunk 2] [Chunk 3 | Page 4]", [text("A"), cite(1, 2), cite(3)]],
  ["A【05662e005d5b6c30 Chunk 1】【05662e005d5b6c30 Chunk 3】.", [text("A"), cite(1), cite(3), text(".")]],
  ["Up to **300 scans** [Chunk 4]", [text("Up to "), text("300 scans", true), cite(4)]],
  ["**Yes [Chunk 1]** ok", [text("Yes", true), cite(1), text(" ok")]],
])("%s", (answer, parts) => {
  expect(parseAnswer(answer)).toEqual(parts);
});

test.each(["2 ** 3 ** 4", "half [Chunk", "**half", "see [1] and [Chunky 2]", "<b>x</b>", ""])("leaves %j alone", (answer) => {
  expect(parseAnswer(answer).map((p) => (p.type === "text" && !p.bold ? p.text : "?")).join("")).toBe(answer);
});
