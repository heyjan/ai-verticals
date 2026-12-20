#!/usr/bin/env node

import process from "node:process";
import { pathToFileURL } from "node:url";

import { captureCommand, createLogger, isCiRun, runAsHook } from "./lib.mjs";

const TAG = "branch-guard";
const PROTECTED_BRANCHES = new Set(["main", "master"]);

export async function runBranchGuard({ rootDir = process.cwd() } = {}) {
    const log = createLogger(TAG);

    if (isCiRun()) {
        log.info("CI run; skipping (branch protection on the server applies).");
        return 0;
    }

    const head = await captureCommand("git", ["rev-parse", "--verify", "--quiet", "HEAD"], { cwd: rootDir });
    if (head.code !== 0) {
        log.info("No commits yet; allowing the initial commit.");
        return 0;
    }

    const branch = await captureCommand("git", ["symbolic-ref", "--quiet", "--short", "HEAD"], { cwd: rootDir });
    const name = branch.stdout.trim();
    if (branch.code === 0 && PROTECTED_BRANCHES.has(name)) {
        log.error(`FAILED: do not commit directly to \`${name}\`. Create a branch: \`git switch -c <topic>\`.`);
        return 1;
    }

    log.info(`OK: committing on ${name || "a detached HEAD"}.`);
    return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    await runAsHook(TAG, () => runBranchGuard());
}
