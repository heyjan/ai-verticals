#!/usr/bin/env node

import path from "node:path";
import process from "node:process";
import { pathToFileURL } from "node:url";

import { createLogger, fileExists, loadConformance, partitionPackages, reportPending, runAsHook, runPnpm } from "./lib.mjs";

const TAG = "dead-code-node";
const PACKAGE_MANIFEST_NAME = "package.json";
const ROOT_TOOLING_DIR = "scripts/pre-commit";

function knipWorkspace(packageDir) {
    return packageDir === ROOT_TOOLING_DIR ? "." : packageDir;
}

export async function runNodeDeadCodeCheck({ rootDir = process.cwd() } = {}) {
    const log = createLogger(TAG);

    if (!(await fileExists(path.join(rootDir, PACKAGE_MANIFEST_NAME)))) {
        log.info("No package.json; skipping knip.");
        return 0;
    }

    const conformance = await loadConformance(rootDir);
    const { enforced, pending } = partitionPackages(conformance, "knip", conformance.nodePackages);
    reportPending(log, "knip", pending);

    for (const packageDir of enforced) {
        const workspace = knipWorkspace(packageDir);
        log.info(`Running knip on workspace ${workspace} (unused files, exports, and dependencies).`);
        const exitCode = await runPnpm(["exec", "knip", "--workspace", workspace], { cwd: rootDir });
        if (exitCode !== 0) {
            log.error(
                "FAILED: knip found dead code, or is not installed (`pnpm add -D -w knip`). Delete the unused code; do not widen knip.json ignores.",
            );
            return 1;
        }
    }

    return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    await runAsHook(TAG, () => runNodeDeadCodeCheck());
}
