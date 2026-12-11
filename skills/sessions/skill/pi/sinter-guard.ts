// Sinter guard shim for Pi workers (spec D5). Every tool call goes to guard_pi.py; on allow, the judge's resolved path is
// written into the input, so Pi opens exactly the path that was judged. All judgement lives in guard_pi.py.
// Config: JSON file named by env SINTER_PI_GUARD_CONFIG = {python, guard, clone, brief, private?}, absolute paths (runner
// writes it); `private` (a private run's config, j277 S6) goes to the guard as --private.
// Fail closed: no config, spawn error, timeout, non-zero exit, junk answer -> block; those reasons start UNAVAILABLE,
// which the runner counts (D2). Must be the only tool_call handler (run Pi with -ne): a later one could change the path.
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { isAbsolute } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const UNAVAILABLE = "Sinter guard unavailable";
const TIMEOUT_MS = 10_000;
const CONFIG_KEYS = ["python", "guard", "clone", "brief"] as const;

type GuardConfig = Record<(typeof CONFIG_KEYS)[number], string> & { private?: string };
type Block = { block: true; reason: string };

function readConfig(): GuardConfig | undefined {
  try {
    const file = process.env.SINTER_PI_GUARD_CONFIG;
    if (!file) return undefined;
    const parsed: unknown = JSON.parse(readFileSync(file, "utf8"));
    if (typeof parsed !== "object" || parsed === null) return undefined;
    const record = parsed as Record<string, unknown>;
    // absolute only: a relative python or guard would resolve against PATH or the clone (cwd), which the worker writes
    const complete = CONFIG_KEYS.every((key) => {
      const value = record[key];
      return typeof value === "string" && isAbsolute(value);
    });
    // optional, but when there it must be an absolute path too: a bad one never falls back to a clone run's roots
    const privateFile = record.private;
    const privateOk = privateFile === undefined || (typeof privateFile === "string" && isAbsolute(privateFile));
    return complete && privateOk ? (record as GuardConfig) : undefined;
  } catch {
    return undefined;
  }
}

function unavailable(why: string): Block {
  return { block: true, reason: `${UNAVAILABLE}: ${why}` };
}

function judge(config: GuardConfig, toolName: string, input: Record<string, unknown>): Block | undefined {
  // -I: isolated python, so no PYTHONPATH or file in the clone (cwd) can shadow the guard's stdlib imports
  const args = ["-I", config.guard, "--clone", config.clone, "--brief", config.brief];
  if (config.private !== undefined) args.push("--private", config.private);
  const run = spawnSync(config.python, args, {
    input: JSON.stringify({ toolName, input }),
    encoding: "utf8",
    timeout: TIMEOUT_MS,
    windowsHide: true,
  });
  if (run.error) return unavailable(run.error.message);
  if (run.status !== 0) return unavailable(`exit ${run.status ?? run.signal}`);
  let answer: unknown;
  try {
    answer = JSON.parse(run.stdout);
  } catch {
    return unavailable("unparsable answer");
  }
  const decision = (typeof answer === "object" && answer !== null ? answer : {}) as Record<string, unknown>;
  if (decision.block === false && typeof decision.path === "string" && decision.path !== "") {
    input.path = decision.path; // input is mutable and not re-validated (Pi docs, tool_call)
    return undefined;
  }
  if (decision.block === true && typeof decision.reason === "string") return { block: true, reason: decision.reason };
  return unavailable("unparsable answer");
}

export default function (pi: ExtensionAPI): void {
  const config = readConfig(); // read once at load: a later change to the file changes nothing
  pi.on("tool_call", (event) => {
    if (!config) return unavailable("config");
    return judge(config, event.toolName, event.input as Record<string, unknown>);
  });
  pi.on("user_bash", () => ({
    result: { output: "Sinter guard: no shell for Pi workers", exitCode: 1, cancelled: false, truncated: false },
  }));
}
