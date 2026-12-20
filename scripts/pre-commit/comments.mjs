import { spawn } from "node:child_process";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { parse as parseTemplate } from "@vue/compiler-dom";
import { parse as parseSfc } from "@vue/compiler-sfc";
import { parseSync } from "oxc-parser";

import { UV_MISSING_HINT, isCommandNotFound } from "./lib.mjs";

export const COMMENT_PATHSPECS = ["*.js", "*.jsx", "*.ts", "*.tsx", "*.mjs", "*.cjs", "*.mts", "*.cts", "*.vue", "*.py"];

const PYTHON_HELPER = path.join(path.dirname(fileURLToPath(import.meta.url)), "python_comments.py");
const PYTHON_VERSION = "3.14";
const TEMPLATE_COMMENT = 3;
const TEMPLATE_TEXT = 2;

const SCRIPT_DIRECTIVE =
    /^\s*(?:eslint|oxlint|global\s|globals\s|jshint|istanbul|c8\s|v8\s|prettier-ignore|biome-ignore|@ts-|#__PURE__|@__PURE__|#__NO_SIDE_EFFECTS__|@__NO_SIDE_EFFECTS__|@vite-ignore|webpack[A-Z]|@vue-|@jsx|@refresh)/u;
const PYTHON_DIRECTIVE = /^#\s*(?:noqa|type:|pragma|fmt:|ruff:|ty:|isort:|pyright:|mypy:|pylint:|nosec)/u;
const TEMPLATE_DIRECTIVE = /^\s*(?:eslint|oxlint|prettier-ignore|@vue-)/u;
const LICENSE = /SPDX-License-Identifier|@license|@preserve|^\s*\**\s*Copyright\b/u;
const PYTHON_ENCODING = /^#.*coding[:=]/u;

function isScriptKept(comment) {
    if (comment.type === "Block" && comment.value.startsWith("!")) {
        return true;
    }
    if (comment.type === "Line" && comment.value.startsWith("/ <reference")) {
        return true;
    }
    return SCRIPT_DIRECTIVE.test(comment.value) || LICENSE.test(comment.value);
}

function isPythonKept(text, line) {
    if (line === 1 && text.startsWith("#!")) {
        return true;
    }
    if (line <= 2 && PYTHON_ENCODING.test(text)) {
        return true;
    }
    return PYTHON_DIRECTIVE.test(text) || LICENSE.test(text);
}

function lineOf(source, offset) {
    let line = 1;
    for (let index = source.indexOf("\n"); index !== -1 && index < offset; index = source.indexOf("\n", index + 1)) {
        line += 1;
    }
    return line;
}

function isHorizontalSpace(character) {
    return character === " " || character === "\t";
}

function isWordCharacter(character) {
    return character !== undefined && /[\w$]/u.test(character);
}

function mergeRanges(source, ranges) {
    const sorted = ranges.toSorted((left, right) => left.start - right.start);
    const merged = [];
    for (const range of sorted) {
        const last = merged.at(-1);
        if (last && /^[ \t]*$/u.test(source.slice(last.end, range.start))) {
            last.end = Math.max(last.end, range.end);
            continue;
        }
        merged.push({ start: range.start, end: range.end });
    }
    return merged;
}

function lineBounds(source, start, end) {
    const lineStart = source.lastIndexOf("\n", start - 1) + 1;
    const newline = source.indexOf("\n", end);
    return { lineStart, lineEnd: newline === -1 ? source.length : newline };
}

function isBlankLineAt(source, offset) {
    const newline = source.indexOf("\n", offset);
    const line = source.slice(offset, newline === -1 ? source.length : newline);
    return newline !== -1 && line.trim() === "";
}

function removeWholeLines(source, lineStart, lineEnd) {
    if (lineEnd === source.length) {
        const cut = lineStart > 0 ? lineStart - 1 : 0;
        return source.slice(0, cut) + (lineStart > 0 ? "\n" : "");
    }
    let output = source.slice(0, lineStart) + source.slice(lineEnd + 1);
    const previousIsBlank = lineStart === 0 || isBlankLineAt(output, output.lastIndexOf("\n", lineStart - 2) + 1);
    if (previousIsBlank && isBlankLineAt(output, lineStart)) {
        output = output.slice(0, lineStart) + output.slice(output.indexOf("\n", lineStart) + 1);
    }
    return output;
}

function removeRange(source, { start, end }) {
    const { lineStart, lineEnd } = lineBounds(source, start, end);
    const before = source.slice(lineStart, start);
    const after = source.slice(end, lineEnd);
    if (before.trim() === "" && after.trim() === "") {
        return removeWholeLines(source, lineStart, lineEnd);
    }
    if (after.trim() === "") {
        let cut = start;
        while (cut > lineStart && isHorizontalSpace(source[cut - 1])) {
            cut -= 1;
        }
        return source.slice(0, cut) + source.slice(end);
    }
    let cut = start;
    while (cut > lineStart && isHorizontalSpace(source[cut - 1])) {
        cut -= 1;
    }
    let resume = end;
    while (resume < lineEnd && isHorizontalSpace(source[resume])) {
        resume += 1;
    }
    if (cut === lineStart) {
        return source.slice(0, start) + source.slice(resume);
    }
    return source.slice(0, cut) + inlineGlue(source, { cut, start, end, resume }) + source.slice(resume);
}

function inlineGlue(source, { cut, start, end, resume }) {
    if (source.slice(start, end).includes("\n")) {
        return "\n";
    }
    const spaced = cut < start || resume > end;
    const joinsWords = isWordCharacter(source[cut - 1]) && isWordCharacter(source[resume]);
    if (joinsWords || (spaced && resume > end && !isClosingPunctuation(source[resume]))) {
        return " ";
    }
    return "";
}

function isClosingPunctuation(character) {
    return character !== undefined && ",;)]}.".includes(character);
}

export function removeRanges(source, ranges) {
    let output = source;
    for (const range of mergeRanges(source, ranges).toReversed()) {
        output = removeRange(output, range);
    }
    return output.replace(/\n(?:[ \t]*\n)+$/u, "\n");
}

const SCRIPT_POSITION_KEYS = new Set(["start", "end", "loc", "range"]);
const TEMPLATE_POSITION_KEYS = new Set(["loc", "nameLoc", "source"]);

function withoutScriptPositions(key, value) {
    return SCRIPT_POSITION_KEYS.has(key) ? undefined : value;
}

function withoutTemplatePositions(key, value) {
    return TEMPLATE_POSITION_KEYS.has(key) ? undefined : value;
}

function scriptShape(filename, source) {
    const result = parseSync(filename, source);
    if (result.errors.length > 0) {
        return { error: result.errors[0].message };
    }
    return { shape: JSON.stringify(result.program, withoutScriptPositions), comments: result.comments };
}

function scriptFilename(lang) {
    return `block.${lang && lang.length > 0 ? lang : "js"}`;
}

function collectScript(filename, source, offset, removed, kept) {
    const parsed = scriptShape(filename, source);
    if (parsed.error !== undefined) {
        return parsed.error;
    }
    const hashbangEnd = source.startsWith("#!") ? source.indexOf("\n") : -1;
    for (const comment of parsed.comments.filter((found) => found.start > hashbangEnd)) {
        const range = { start: offset + comment.start, end: offset + comment.end };
        (isScriptKept(comment) ? kept : removed).push(range);
    }
    return null;
}

function templateChildren(node) {
    return Array.isArray(node.children) ? node.children : [];
}

function collectTemplateComments(node, offset, removed, kept) {
    for (const child of templateChildren(node)) {
        if (child.type === TEMPLATE_COMMENT) {
            const range = { start: offset + child.loc.start.offset, end: offset + child.loc.end.offset };
            (TEMPLATE_DIRECTIVE.test(child.content) ? kept : removed).push(range);
            continue;
        }
        collectTemplateComments(child, offset, removed, kept);
    }
}

function templateShape(content) {
    function canonical(node) {
        const children = [];
        for (const child of templateChildren(node)) {
            const last = children.at(-1);
            if (child.type === TEMPLATE_TEXT && last?.type === TEMPLATE_TEXT) {
                last.content += child.content;
                continue;
            }
            children.push(child.type === TEMPLATE_TEXT ? { type: TEMPLATE_TEXT, content: child.content } : canonical(child));
        }
        for (const child of children) {
            if (child.type === TEMPLATE_TEXT) {
                child.content = child.content.replaceAll(/\s+/gu, " ");
            }
        }
        return { ...node, children };
    }
    return JSON.stringify(canonical(parseTemplate(content, { comments: false })).children, withoutTemplatePositions);
}

function sfcBlocks(source) {
    const { descriptor, errors } = parseSfc(source, { sourceMap: false });
    if (errors.length > 0) {
        return { error: String(errors[0].message ?? errors[0]) };
    }
    const scripts = [descriptor.script, descriptor.scriptSetup].filter((block) => block !== null);
    return { template: descriptor.template, scripts, styles: descriptor.styles.map((block) => block.content) };
}

function analyzeVue(source) {
    const blocks = sfcBlocks(source);
    if (blocks.error !== undefined) {
        return { error: blocks.error };
    }
    const removed = [];
    const kept = [];
    if (blocks.template !== null) {
        const offset = blocks.template.loc.start.offset;
        collectTemplateComments(parseTemplate(blocks.template.content, { comments: true }), offset, removed, kept);
    }
    for (const block of blocks.scripts) {
        const error = collectScript(scriptFilename(block.lang), block.content, block.loc.start.offset, removed, kept);
        if (error !== null) {
            return { error };
        }
    }
    return { removed, kept };
}

function vueShape(source) {
    const blocks = sfcBlocks(source);
    if (blocks.error !== undefined) {
        return { error: blocks.error };
    }
    const scripts = blocks.scripts.map((block) => scriptShape(scriptFilename(block.lang), block.content));
    const failed = scripts.find((script) => script.error !== undefined);
    if (failed) {
        return { error: failed.error };
    }
    const template = blocks.template === null ? "" : templateShape(blocks.template.content);
    return { shape: JSON.stringify([template, scripts.map((script) => script.shape), blocks.styles]) };
}

function analyzeScript(file, source) {
    const removed = [];
    const kept = [];
    const error = collectScript(path.basename(file), source, 0, removed, kept);
    return error === null ? { removed, kept } : { error };
}

function shapeOf(file, source) {
    return file.endsWith(".vue") ? vueShape(source) : scriptShape(path.basename(file), source);
}

function finishScriptFile(file, source, analysis) {
    if (analysis.error !== undefined) {
        return { file, error: `parse failed: ${analysis.error}` };
    }
    const keptLines = analysis.kept.map((range) => lineOf(source, range.start));
    if (analysis.removed.length === 0) {
        return { file, removed: 0, keptLines, comments: [], output: source };
    }
    const comments = analysis.removed
        .toSorted((left, right) => left.start - right.start)
        .map((range) => ({ line: lineOf(source, range.start), text: source.slice(range.start, range.end) }));
    const output = removeRanges(source, analysis.removed);
    const before = shapeOf(file, source);
    const after = shapeOf(file, output);
    if (after.error !== undefined || before.shape !== after.shape) {
        return { file, error: "refused: removing the comments would change the syntax tree" };
    }
    return { file, removed: analysis.removed.length, keptLines, comments, output };
}

function runPythonHelper(mode, payload, rootDir) {
    return new Promise((resolve, reject) => {
        const args = ["run", "--no-project", "--quiet", "--python", PYTHON_VERSION, "python", "-I", PYTHON_HELPER, mode];
        const child = spawn("uv", args, { cwd: rootDir, stdio: ["pipe", "pipe", "inherit"] });
        const chunks = [];
        child.stdout.on("data", (chunk) => chunks.push(chunk));
        child.on("error", (error) => {
            reject(isCommandNotFound(error) ? new Error(UV_MISSING_HINT, { cause: error }) : error);
        });
        child.on("close", (code) => {
            if (code !== 0) {
                reject(new Error(`python_comments.py ${mode} exited with ${code ?? "a signal"}`));
                return;
            }
            resolve(JSON.parse(Buffer.concat(chunks).toString("utf8")));
        });
        child.stdin.end(JSON.stringify(payload));
    });
}

function pythonOffsets(source) {
    const starts = [0];
    for (let index = source.indexOf("\n"); index !== -1; index = source.indexOf("\n", index + 1)) {
        starts.push(index + 1);
    }
    return ([row, column]) => {
        const lineStart = starts[row - 1] ?? source.length;
        const prefix = Array.from(source.slice(lineStart, starts[row] ?? source.length)).slice(0, column).join("");
        return lineStart + prefix.length;
    };
}

async function analyzePython(rootDir, entries) {
    if (entries.length === 0) {
        return [];
    }
    const tokens = await runPythonHelper("comments", entries.map(({ file }) => file), rootDir);
    const drafts = entries.map(({ file, source }, index) => {
        const found = tokens[index];
        if (found.error !== undefined) {
            return { file, error: `parse failed: ${found.error}` };
        }
        const toOffset = pythonOffsets(source);
        const removed = [];
        const keptLines = [];
        const comments = [];
        for (const comment of found.comments) {
            if (isPythonKept(comment.text, comment.start[0])) {
                keptLines.push(comment.start[0]);
                continue;
            }
            removed.push({ start: toOffset(comment.start), end: toOffset(comment.end) });
            comments.push({ line: comment.start[0], text: comment.text });
        }
        const output = removed.length > 0 ? removeRanges(source, removed) : source;
        return { file, removed: removed.length, keptLines, comments, output };
    });
    const changed = drafts.filter((draft) => draft.error === undefined && draft.removed > 0);
    const verdicts = await runPythonHelper(
        "verify",
        changed.map((draft) => ({ file: draft.file, stripped: draft.output })),
        rootDir,
    );
    const refused = new Set(changed.filter((_, index) => verdicts[index] !== true).map((draft) => draft.file));
    return drafts.map((draft) =>
        refused.has(draft.file) ? { file: draft.file, error: "refused: removing the comments would change the syntax tree" } : draft,
    );
}

export async function stripComments(rootDir, files) {
    const entries = await Promise.all(
        files.map(async (file) => ({ file, source: await readFile(path.join(rootDir, file), "utf8") })),
    );
    const unsupported = entries.filter(({ source }) => source.includes("\r"));
    const supported = entries.filter(({ source }) => !source.includes("\r"));
    const python = supported.filter(({ file }) => file.endsWith(".py"));
    const scripts = supported.filter(({ file }) => !file.endsWith(".py"));
    const results = scripts.map(({ file, source }) =>
        finishScriptFile(file, source, file.endsWith(".vue") ? analyzeVue(source) : analyzeScript(file, source)),
    );
    results.push(...(await analyzePython(rootDir, python)));
    results.push(...unsupported.map(({ file }) => ({ file, error: "skipped: CRLF line endings are not supported" })));
    return results.toSorted((left, right) => left.file.localeCompare(right.file));
}
