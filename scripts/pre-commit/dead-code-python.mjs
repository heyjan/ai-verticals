#!/usr/bin/env node

import path from "node:path";
import process from "node:process";
import { pathToFileURL } from "node:url";

import { createLogger, listPackageFiles, loadConformance, partitionPackages, reportPending, runAsHook, runUv } from "./lib.mjs";

const TAG = "dead-code-python";
const MIN_CONFIDENCE = "60";

export async function runPythonDeadCodeCheck({ rootDir = process.cwd() } = {}) {
    const log = createLogger(TAG);
    const conformance = await loadConformance(rootDir);
    const { enforced, pending } = partitionPackages(conformance, "vulture", conformance.pythonPackages);
    reportPending(log, "vulture", pending);

    for (const packageDir of enforced) {
        const sources = await listPackageFiles(rootDir, packageDir, ["*.py"]);
        if (sources.length === 0) {
            continue;
        }

        log.info(`${packageDir}: running vulture (min confidence ${MIN_CONFIDENCE}%).`);
        const relativeSources = sources.map((file) => path.relative(packageDir, file));
        const exitCode = await runUv(
            ["run", "--frozen", "vulture", "--min-confidence", MIN_CONFIDENCE, ...relativeSources],
            { cwd: path.join(rootDir, packageDir) },
        );
        if (exitCode !== 0) {
            log.error(
                `FAILED: vulture found dead code in ${packageDir}, or is not installed (\`uv add --dev vulture\`). Delete the unused code. Framework entry points go in [tool.vulture] in ${packageDir}/pyproject.toml, nowhere else.`,
            );
            return 1;
        }
    }

    return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    await runAsHook(TAG, () => runPythonDeadCodeCheck());
}
