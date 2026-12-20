#!/usr/bin/env node

import process from "node:process";
import { pathToFileURL } from "node:url";

import { COMMENT_PATHSPECS, stripComments } from "./comments.mjs";
import { createLogger, listPackageFiles, loadConformance, partitionPackages, reportPending, runAsHook } from "./lib.mjs";

const TAG = "no-comments";

export async function runNoCommentsCheck({ rootDir = process.cwd() } = {}) {
    const log = createLogger(TAG);
    const conformance = await loadConformance(rootDir);
    const packages = [...conformance.nodePackages, ...conformance.pythonPackages];
    const { enforced, pending } = partitionPackages(conformance, TAG, packages);
    reportPending(log, TAG, pending);

    const files = (await Promise.all(enforced.map((dir) => listPackageFiles(rootDir, dir, COMMENT_PATHSPECS)))).flat();
    const results = await stripComments(rootDir, files);
    const failures = results.filter((result) => result.error !== undefined || result.removed > 0);
    for (const result of failures) {
        log.error(`${result.file}: ${result.error ?? `${result.removed} comment(s)`}`);
    }
    if (failures.length > 0) {
        log.error("FAILED: remove the comments: `node scripts/pre-commit/strip-comments.mjs --write <path>`.");
        return 1;
    }

    log.info(`OK: ${files.length} file(s) in ${enforced.join(", ") || "no packages"} have no comments.`);
    return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    await runAsHook(TAG, () => runNoCommentsCheck());
}
