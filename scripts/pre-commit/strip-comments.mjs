#!/usr/bin/env node

import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { pathToFileURL } from "node:url";

import { COMMENT_PATHSPECS, stripComments } from "./comments.mjs";
import { captureCommand, createLogger, listPackageFiles, runAsHook } from "./lib.mjs";

const TAG = "strip-comments";
const USAGE = "Usage: node scripts/pre-commit/strip-comments.mjs [--write] [--report <file.md>] <path>...";

function parseArguments(argv) {
    const options = { write: false, report: null, targets: [], unknown: [] };
    for (let index = 0; index < argv.length; index += 1) {
        const argument = argv[index];
        if (argument === "--write") {
            options.write = true;
        } else if (argument === "--report") {
            options.report = argv[index + 1] ?? null;
            index += 1;
        } else if (argument.startsWith("-")) {
            options.unknown.push(argument);
        } else {
            options.targets.push(argument);
        }
    }
    return options;
}

async function repositoryRoot() {
    const { code, stdout } = await captureCommand("git", ["rev-parse", "--show-toplevel"]);
    if (code !== 0) {
        throw new Error("Run this inside the repository checkout.");
    }
    return stdout.trim();
}

function toRepositoryPath(rootDir, target) {
    const relative = path.relative(rootDir, path.resolve(target)).replaceAll("\\", "/");
    return relative.length === 0 ? "." : relative;
}

function fence(text) {
    const longest = Math.max(2, ...Array.from(text.matchAll(/`+/gu), (match) => match[0].length));
    return "`".repeat(longest + 1);
}

function renderReport(results, targets) {
    const lines = [
        `# Comments removed from ${targets.join(", ")}`,
        "",
        "Move any knowledge worth keeping (why, constraints, incidents) into docs/ before committing the strip.",
        "",
    ];
    for (const result of results.filter((entry) => entry.removed > 0)) {
        lines.push(`## ${result.file}`, "");
        for (const comment of result.comments) {
            const marker = fence(comment.text);
            lines.push(`Line ${comment.line}:`, "", marker, comment.text, marker, "");
        }
    }
    return `${lines.join("\n")}\n`;
}

function logResult(log, result) {
    if (result.error !== undefined) {
        log.error(`${result.file}: ${result.error}`);
        return;
    }
    for (const line of result.keptLines) {
        log.info(`${result.file}:${line}: kept (directive or license, fix the code instead of ignoring it)`);
    }
    if (result.removed > 0) {
        log.info(`${result.file}: ${result.removed} comment(s)`);
    }
}

export async function runStripComments(argv) {
    const log = createLogger(TAG);
    const { write, report, targets, unknown } = parseArguments(argv);
    if (targets.length === 0 || unknown.length > 0 || report === "") {
        log.error(USAGE);
        return 2;
    }

    const rootDir = await repositoryRoot();
    const lists = await Promise.all(
        targets.map((target) => listPackageFiles(rootDir, toRepositoryPath(rootDir, target), COMMENT_PATHSPECS)),
    );
    const files = [...new Set(lists.flat())];
    const results = await stripComments(rootDir, files);
    const changed = results.filter((result) => result.error === undefined && result.removed > 0);
    const errors = results.filter((result) => result.error !== undefined).length;

    for (const result of results) {
        logResult(log, result);
    }
    if (write) {
        await Promise.all(changed.map((result) => writeFile(path.join(rootDir, result.file), result.output, "utf8")));
    }
    if (report !== null) {
        await mkdir(path.dirname(path.resolve(report)), { recursive: true });
        await writeFile(path.resolve(report), renderReport(results, targets), "utf8");
        log.info(`Wrote the removed comments to ${report}.`);
    }

    const removed = changed.reduce((total, result) => total + result.removed, 0);
    const action = write ? "Removed" : "Would remove";
    log.info(`${action} ${removed} comment(s) in ${changed.length} of ${files.length} file(s); ${errors} file(s) left unchanged.`);
    if (!write && removed > 0) {
        log.info("Dry run. Pass --write to apply.");
    }
    return errors > 0 ? 1 : 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    await runAsHook(TAG, () => runStripComments(process.argv.slice(2)));
}
