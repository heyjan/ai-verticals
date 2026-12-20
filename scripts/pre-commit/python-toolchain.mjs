#!/usr/bin/env node

import path from "node:path";
import process from "node:process";
import { pathToFileURL } from "node:url";

import {
    createLogger,
    fileExists,
    findExistingFiles,
    loadConformance,
    partitionPackages,
    reportPending,
    runAsHook,
    runUv,
} from "./lib.mjs";

const TAG = "python-toolchain";
const PROJECT_MANIFEST_NAME = "pyproject.toml";
const LOCKFILE_NAME = "uv.lock";

const FORBIDDEN_PACKAGING_FILES = [
    "requirements.txt",
    "requirements-dev.txt",
    "Pipfile",
    "Pipfile.lock",
    "poetry.lock",
    "pdm.lock",
    "setup.py",
];

const FORBIDDEN_LINTER_CONFIGS = [".flake8", ".isort.cfg", ".pylintrc", "pylintrc"];

const FORBIDDEN_TYPE_CHECKER_CONFIGS = ["mypy.ini", ".mypy.ini", "pyrightconfig.json"];

const FORBIDDEN_FILES = [
    { names: FORBIDDEN_PACKAGING_FILES, message: "uv is the only allowed Python package manager." },
    { names: FORBIDDEN_LINTER_CONFIGS, message: "ruff is the only allowed Python linter and formatter." },
    { names: FORBIDDEN_TYPE_CHECKER_CONFIGS, message: "ty is the only allowed Python type checker." },
];

const LOCK_CHECK = { label: "uv lock --check", args: ["lock", "--check"], hint: "Run `uv lock` and commit uv.lock." };

const GATED_CHECKS = [
    {
        gate: "ruff",
        label: "ruff check",
        args: ["run", "--frozen", "ruff", "check"],
        hint: "Run `uv run ruff check --fix` (install with `uv add --dev ruff`).",
    },
    {
        gate: "ruff-format",
        label: "ruff format --check",
        args: ["run", "--frozen", "ruff", "format", "--check"],
        hint: "Run `uv run ruff format` (install with `uv add --dev ruff`).",
    },
    {
        gate: "ty",
        label: "ty check",
        args: ["run", "--frozen", "ty", "check", "--error-on-warning"],
        hint: "Fix the type errors (install with `uv add --dev ty`). Do not add ignore comments.",
    },
];

async function findForbiddenFiles(rootDir, packageDirs, log) {
    for (const { names, message } of FORBIDDEN_FILES) {
        const paths = ["", ...packageDirs].flatMap((dir) => names.map((name) => path.join(dir, name)));
        const found = await findExistingFiles(rootDir, paths);
        if (found.length > 0) {
            log.error(`${message} Remove: ${found.join(", ")}`);
            return true;
        }
    }
    return false;
}

async function runCheck(rootDir, packageDir, { label, args, hint }, log) {
    log.info(`${packageDir}: running ${label}.`);
    const exitCode = await runUv(args, { cwd: path.join(rootDir, packageDir) });
    if (exitCode !== 0) {
        log.error(`FAILED: ${packageDir}: ${label}. ${hint}`);
        return false;
    }
    return true;
}

export async function runPythonToolchainCheck({ rootDir = process.cwd() } = {}) {
    const log = createLogger(TAG);
    const conformance = await loadConformance(rootDir);
    const packageDirs = conformance.pythonPackages;

    if (await findForbiddenFiles(rootDir, packageDirs, log)) {
        return 1;
    }

    for (const packageDir of packageDirs) {
        if (!(await fileExists(path.join(rootDir, packageDir, PROJECT_MANIFEST_NAME)))) {
            log.error(`FAILED: ${packageDir} is listed in conformance.json but has no pyproject.toml.`);
            return 1;
        }
        if (!(await fileExists(path.join(rootDir, packageDir, LOCKFILE_NAME)))) {
            log.error(`FAILED: ${packageDir}/pyproject.toml exists but uv.lock is missing. Run \`uv lock\` and retry.`);
            return 1;
        }
        if (!(await runCheck(rootDir, packageDir, LOCK_CHECK, log))) {
            return 1;
        }
    }

    for (const check of GATED_CHECKS) {
        const { enforced, pending } = partitionPackages(conformance, check.gate, packageDirs);
        reportPending(log, check.gate, pending);
        for (const packageDir of enforced) {
            if (!(await runCheck(rootDir, packageDir, check, log))) {
                return 1;
            }
        }
    }

    return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    await runAsHook(TAG, () => runPythonToolchainCheck());
}
