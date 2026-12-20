import path from "node:path";

import { capturePnpm, fileExists, listPackageFiles, partitionPackages, reportPending, runPnpm } from "./lib.mjs";

const TSCONFIG_NAME = "tsconfig.json";
const TYPESCRIPT_PATHSPECS = ["*.ts", "*.tsx", "*.mts", "*.cts", "*.vue"];
const VUE_PATHSPECS = ["*.vue"];

export const REQUIRED_COMPILER_OPTIONS = [
    "strict",
    "noUncheckedIndexedAccess",
    "noImplicitOverride",
    "noImplicitReturns",
    "noFallthroughCasesInSwitch",
];

export async function detectTypeScript(rootDir, packageDir) {
    const sources = await listPackageFiles(rootDir, packageDir, TYPESCRIPT_PATHSPECS);
    const vueSources = await listPackageFiles(rootDir, packageDir, VUE_PATHSPECS);
    return {
        hasSources: sources.length > 0,
        hasVue: vueSources.length > 0,
        hasConfig: await fileExists(path.join(rootDir, packageDir, TSCONFIG_NAME)),
    };
}

export function findMissingStrictOptions(compilerOptions) {
    return REQUIRED_COMPILER_OPTIONS.filter((option) => compilerOptions?.[option] !== true);
}

async function checkStrictConfig(rootDir, packageDir, log) {
    const project = path.join(packageDir, TSCONFIG_NAME);
    const { code, stdout, stderr } = await capturePnpm(["exec", "tsc", "--showConfig", "-p", project], { cwd: rootDir });
    if (code !== 0) {
        log.error(`FAILED: \`tsc --showConfig -p ${project}\` failed. Install TypeScript (\`pnpm add -D -w typescript\`).\n${stderr}`);
        return false;
    }
    const missing = findMissingStrictOptions(JSON.parse(stdout).compilerOptions);
    if (missing.length > 0) {
        log.error(
            `FAILED: ${project} must enable: ${missing.join(", ")}. Extend ../tsconfig.base.json instead of loosening it.`,
        );
        return false;
    }
    return true;
}

async function runTypedChecks(rootDir, packageDir, log) {
    const { hasSources, hasVue, hasConfig } = await detectTypeScript(rootDir, packageDir);
    if (!hasSources) {
        return runPlainLint(rootDir, [packageDir], log);
    }
    if (!hasConfig) {
        log.error(`FAILED: ${packageDir} has TypeScript sources but no tsconfig.json that extends ../tsconfig.base.json.`);
        return 1;
    }

    log.info(`Checking ${packageDir}/tsconfig.json strictness.`);
    if (!(await checkStrictConfig(rootDir, packageDir, log))) {
        return 1;
    }

    log.info(`Running oxlint with type-aware rules and type checking on ${packageDir}.`);
    const lintCode = await runPnpm(["exec", "oxlint", "--type-aware", "--type-check", "--deny-warnings", packageDir], {
        cwd: rootDir,
    });
    if (lintCode !== 0) {
        log.error(
            "FAILED: oxlint reported lint or type errors, or is not installed (`pnpm add -D -w oxlint oxlint-tsgolint typescript`).",
        );
        return 1;
    }

    if (hasVue) {
        log.info(`Running vue-tsc for .vue files in ${packageDir}.`);
        const vueCode = await runPnpm(["--dir", packageDir, "exec", "vue-tsc", "--noEmit"], { cwd: rootDir });
        if (vueCode !== 0) {
            log.error(`FAILED: vue-tsc reported type errors, or is not installed in ${packageDir} (\`pnpm add -D vue-tsc\`).`);
            return 1;
        }
    }
    return 0;
}

async function runPlainLint(rootDir, packageDirs, log) {
    if (packageDirs.length === 0) {
        return 0;
    }
    log.info(`Running oxlint on ${packageDirs.join(", ")}.`);
    const exitCode = await runPnpm(["exec", "oxlint", "--deny-warnings", ...packageDirs], { cwd: rootDir });
    if (exitCode !== 0) {
        log.error("FAILED: oxlint reported issues or is not installed (`pnpm add -D -w oxlint`).");
        return 1;
    }
    return 0;
}

export async function runTypeScriptChecks({ rootDir, log, conformance }) {
    const packages = conformance.nodePackages;
    const typed = partitionPackages(conformance, "typecheck", packages);
    const linted = partitionPackages(conformance, "oxlint", typed.pending);
    reportPending(log, "typecheck", typed.pending);
    reportPending(log, "oxlint", linted.pending);

    for (const packageDir of typed.enforced) {
        if ((await runTypedChecks(rootDir, packageDir, log)) !== 0) {
            return 1;
        }
    }
    return runPlainLint(rootDir, linted.enforced, log);
}
