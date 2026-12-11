#!/usr/bin/env node
// Полоски по краю блока запрещены (владелец, 11.12.2026): выделяем фоном, рамкой целиком, значком или подписью.
// Запуск: node scripts/verify-no-stripes.mjs
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";

const SKIP = /(^|\/)(node_modules|dist|build|vendor|coverage|\.next|_archive)\/|^(docs|tests?|e2e|artifacts[^/]*|deliverables|reports|evidence[^/]*|output|archive|legacy)\/|\.(test|spec)\.|\.min\.|verify-no-stripes/;
// Не полоски: ленты времени, спиннеры, галочки, итоги таблиц, значки.
const KEEP = /timeline|\btl\b|tree|spin|loader|loading|busy|chainLog|arrow|caret|check|\btick|total|tfoot|gantt|axis|legend|glyph|journey-|funnel|pg-sw|sn-leg|-now\b/i;
// Осознанные исключения: [файл, фрагмент строки].
const ALLOW = [

];
const W = String.raw`(?:[2-9]|[1-9]\d)(?:\.\d+)?px`;
const RULES = [
  new RegExp(String.raw`border-(?:left|right|inline-start|inline-end)(?:-width)?\s*:\s*(?:(?:solid|dashed)\s+)?${W}(?![^;}"'\n]*transparent)`, "g"),
  new RegExp(String.raw`border-top(?:-width)?\s*:\s*(?:[2-9]|[1-9]\d)px(?![^;}"'\n]*transparent)`, "g"),
  /border-(?:left|inline-start)(?:-color)?\s*:[^;}"'\n]*var\(--[\w-]*(?:accent|ok|warn|danger|success|error)\b[^;}"'\n]*/g,
  new RegExp(String.raw`inset\s+-?${W}\s+0(?:px)?\s+0(?![.\d])`, "g"),
  /border(?:Left|Right|Start|InlineStart)(?:Width\s*:\s*(?:[2-9]|[1-9]\d)\b|\s*:\s*['"`](?:[2-9]|[1-9]\d)px)/g,
  /(?<![\w-])border-(?:[lrse]-(?:2|4|8|\[\d+px\])|t-(?:4|8))(?![\w-])/g,
];

const selector = (s, i) => {
  const open = s.lastIndexOf("{", i);
  if (open < 0) return "";
  const from = Math.max(s.lastIndexOf("}", open), s.lastIndexOf("{", open - 1), s.lastIndexOf(";", open));
  return s.slice(from + 1, open).replace(/:not\([^()]*\)/g, "");
};

const files = execFileSync("git", ["ls-files", "-z"], { encoding: "utf8", maxBuffer: 1 << 26 })
  .split("\0")
  .filter((f) => /\.(css|scss|html|js|jsx|mjs|cjs|ts|tsx|py|j2)$/.test(f) && !SKIP.test(f));

const bad = [];
for (const file of files) {
  let text;
  try { text = readFileSync(file, "utf8"); } catch { continue; }
  for (const rule of RULES) {
    for (const m of text.matchAll(rule)) {
      const start = text.lastIndexOf("\n", m.index) + 1;
      const end = text.indexOf("\n", m.index);
      const line = text.slice(start, end < 0 ? text.length : end);
      if (file.match(/\.(css|scss|html|py|j2|mjs|js)$/) && KEEP.test(selector(text, m.index))) continue;
      if (ALLOW.some(([f, part]) => file.endsWith(f) && line.includes(part))) continue;
      bad.push(`${file}:${text.slice(0, m.index).split("\n").length} ${m[0].trim().slice(0, 100)}`);
    }
  }
}

if (bad.length) {
  console.error(`FAIL: полоски по краю блока (${bad.length})\n${bad.join("\n")}`);
  process.exit(1);
}
console.log("OK: полосок по краю блока нет");
