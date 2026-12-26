// session-command.json beside this file = {python, prefix, sessions} (sinter.py install writes it) and the two env
// values Pi's shells and the hook read: SINTER_PI_PID, SINTER_PI_VERSION. Plumbing only; the hook owns every rule.
import { existsSync, readFileSync } from "node:fs";
import { basename, dirname, isAbsolute, join } from "node:path";
import { fileURLToPath } from "node:url";

export const BARE_PREFIX = "sessions.py"; // sessions_outside.BARE_PREFIX: no prefix in the config
const HERE = dirname(fileURLToPath(import.meta.url));
const CONFIG = join(HERE, "session-command.json");
// Pi's own install record (sessions_pi_session_install PI_RECORD, a test pins it): while there, plain `install` leaves
// this extension alone
const PI_RECORD = join(HERE, "..", "..", "sinter", "installed.json");
export const INSTALL = existsSync(PI_RECORD) ? "sinter.py install --harness pi --apply" : "sinter.py install --apply";
const SESSIONS_NAME = "sessions.py"; // the script `sessions` must name
// outside_hook_core PI_PID_ENV / PI_VERSION_ENV (a test pins them)
const PID_ENV = "SINTER_PI_PID";
const VERSION_ENV = "SINTER_PI_VERSION";

// sessions: the sessions.py the install pinned, null when absent or not an absolute path to it (an old config)
export type Config = { python: string; prefix: string; sessions: string | null };

export function readConfig(): Config | undefined {
  try {
    const text = readFileSync(CONFIG, "utf8");
    const parsed: unknown = JSON.parse(text.charCodeAt(0) === 0xfeff ? text.slice(1) : text);
    if (typeof parsed !== "object" || parsed === null) return undefined;
    const { python, prefix, sessions } = parsed as Record<string, unknown>;
    // absolute only: a relative python would resolve against PATH or the session's cwd, which the model writes
    if (typeof python !== "string" || !isAbsolute(python)) return undefined;
    return {
      python,
      prefix: typeof prefix === "string" && prefix.trim() !== "" ? prefix.trim() : BARE_PREFIX,
      sessions: typeof sessions === "string" && isAbsolute(sessions) && basename(sessions) === SESSIONS_NAME ? sessions : null,
    };
  } catch {
    return undefined;
  }
}

// At load, before any hook call: Pi's own pid (an inherited value is a parent Pi's: overwritten) and Pi's version
// (VERSION of its package; no import -> unset, which the hook's notice says as unknown)
export async function setPiEnv(): Promise<void> {
  process.env[PID_ENV] = String(process.pid);
  delete process.env[VERSION_ENV];
  try {
    // Pi's loader aliases the package for this file's import() too
    const pi = (await import("@earendil-works/pi-coding-agent")) as { VERSION?: unknown };
    const version = pi.VERSION;
    if (typeof version === "string" && version !== "") process.env[VERSION_ENV] = version;
  } catch {
    // version unset
  }
}
