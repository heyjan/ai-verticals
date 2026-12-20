#!/usr/bin/env node

import path from "node:path";
import process from "node:process";
import { pathToFileURL } from "node:url";

import { MIGRATION_GUIDE, fileExists, isCheckEnforced, loadConformance, runAsHook, runPnpm } from "./lib.mjs";

const TAG = "pnpm-audit-prod";
const MIN_SEVERITY = "high";
const LOCKFILE_NAME = "pnpm-lock.yaml";
const PACKAGE_MANIFEST_NAME = "package.json";

export async function runPnpmAuditProd({ rootDir = process.cwd() } = {}) {
    const packageJsonPath = path.join(rootDir, PACKAGE_MANIFEST_NAME);
    const lockfilePath = path.join(rootDir, LOCKFILE_NAME);

    if (!(await fileExists(packageJsonPath))) {
        process.stdout.write(
            "[pnpm-audit-prod] No package.json; skipping production dependency audit.\n",
        );
        return 0;
    }

    if (!(await fileExists(lockfilePath))) {
        process.stderr.write(
            "[pnpm-audit-prod] package.json exists but pnpm-lock.yaml is missing. Run `pnpm install` and retry.\n",
        );
        return 1;
    }

    if (!isCheckEnforced(await loadConformance(rootDir), TAG)) {
        process.stdout.write(`[pnpm-audit-prod] Not enforced yet (see ${MIGRATION_GUIDE}).\n`);
        return 0;
    }

    process.stdout.write(
        `[pnpm-audit-prod] Auditing production dependencies (fail on ${MIN_SEVERITY}+).\n`,
    );

    const exitCode = await runPnpm(["audit", "--prod", `--audit-level=${MIN_SEVERITY}`], { cwd: rootDir });
    if (exitCode !== 0) {
        process.stderr.write("[pnpm-audit-prod] FAILED: production audit reported issues.\n");
    }

    return exitCode === 0 ? 0 : 1;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    await runAsHook(TAG, () => runPnpmAuditProd());
}
