// The board's Pi events beside index.ts's own handlers: event plumbing only, every rule lives in pi_session_hook.py.
// `link` = index.ts's ask (one hook call, which also keeps its binding cache), forget and message type.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import type { Config } from "./config.ts";

export type BoardLink = {
  ask(event: string, ctx: unknown, value?: string): { lines: string[] } | undefined;
  forget(): void;
  customType: string;
};

// config undefined: the hook cannot run, index.ts says so at session start; nothing to register here
export function registerBoard(pi: ExtensionAPI, config: Config | undefined, link: BoardLink): void {
  if (config === undefined) return;
  let running = false; // a run is in progress: a message steers it, else it waits for the next turn

  pi.on("before_agent_start", () => {
    running = true;
    return undefined;
  });

  pi.on("agent_settled", () => {
    running = false;
  });

  // G6: a compaction drops what the model knew of its board binding: the hook's re-briefing, once per compaction.
  // session_compact_failed and a hook failure send nothing.
  pi.on("session_compact", (_event, ctx) => {
    try {
      const reply = link.ask("compact", ctx);
      if (reply === undefined || reply.lines.length === 0) return;
      const content = reply.lines.join("\n");
      pi.sendMessage({ customType: link.customType, content, display: true }, { deliverAs: running ? "steer" : "nextTurn" });
    } catch {
      // nothing injected
    }
  });
}
