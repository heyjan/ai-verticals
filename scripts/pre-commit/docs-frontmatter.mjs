#!/usr/bin/env node

import { readFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { pathToFileURL } from "node:url";

import { createLogger, isCiRun, listStagedFiles, listTrackedFiles, readStagedFile, runAsHook } from "./lib.mjs";

const TAG = "docs-frontmatter";
const DOCS_PATHSPEC = "docs/**/*.md";
const ALLOWED_TYPES = new Set(["architecture-concept", "adr", "prd", "guide"]);
const ALLOWED_STATUSES = new Set(["draft", "active", "deprecated"]);
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;
const TAGS_PATTERN = /^\[\s*"[^"]+"(\s*,\s*"[^"]+")*\s*\]$/;

function unquote(value) {
    const trimmed = value.trim();
    const quoted = trimmed.length >= 2 && trimmed[0] === trimmed.at(-1) && (trimmed[0] === '"' || trimmed[0] === "'");
    return quoted ? trimmed.slice(1, -1) : trimmed;
}

export function parseFrontmatter(content) {
    const lines = content.split(/\r?\n/);
    if (lines[0] !== "---") {
        return null;
    }
    const end = lines.indexOf("---", 1);
    if (end === -1) {
        return null;
    }
    const fields = new Map();
    for (const line of lines.slice(1, end)) {
        const match = /^([A-Za-z_][\w-]*):(.*)$/.exec(line);
        if (match) {
            fields.set(match[1], match[2].trim());
        }
    }
    return fields;
}

export function findFrontmatterProblems(content) {
    const fields = parseFrontmatter(content);
    if (fields === null) {
        return ["missing frontmatter: the file must start with a `---` block"];
    }

    const problems = [];
    const title = unquote(fields.get("title") ?? "");
    if (title.length === 0) {
        problems.push("`title` is missing or empty");
    }
    const type = unquote(fields.get("type") ?? "");
    if (!ALLOWED_TYPES.has(type)) {
        problems.push(`\`type\` must be one of ${[...ALLOWED_TYPES].join(", ")} (got "${type}")`);
    }
    const status = unquote(fields.get("status") ?? "");
    if (!ALLOWED_STATUSES.has(status)) {
        problems.push(`\`status\` must be one of ${[...ALLOWED_STATUSES].join(", ")} (got "${status}")`);
    }
    if (!TAGS_PATTERN.test(fields.get("tags") ?? "")) {
        problems.push('`tags` must be a non-empty inline list like ["tag1", "tag2"]');
    }
    if (!DATE_PATTERN.test(unquote(fields.get("created") ?? ""))) {
        problems.push("`created` must be a YYYY-MM-DD date");
    }
    return problems;
}

export async function runDocsFrontmatterCheck({ rootDir = process.cwd() } = {}) {
    const log = createLogger(TAG);
    const allFiles = isCiRun();
    const pathspecs = [`:(glob)${DOCS_PATHSPEC}`];
    const files = allFiles ? await listTrackedFiles(rootDir, pathspecs) : await listStagedFiles(rootDir, pathspecs);
    if (files.length === 0) {
        log.info(`No ${allFiles ? "" : "staged "}Markdown under docs/; skipping.`);
        return 0;
    }

    const read = allFiles ? (file) => readFile(path.join(rootDir, file), "utf8") : (file) => readStagedFile(rootDir, file);
    let failed = false;
    for (const file of files) {
        const problems = findFrontmatterProblems(await read(file));
        for (const problem of problems) {
            log.error(`${file}: ${problem}`);
        }
        failed ||= problems.length > 0;
    }

    if (failed) {
        log.error("FAILED: fix the YAML frontmatter (required fields are listed in AGENTS.md).");
        return 1;
    }
    log.info(`OK: ${files.length} docs file(s) have valid frontmatter.`);
    return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    await runAsHook(TAG, () => runDocsFrontmatterCheck());
}
