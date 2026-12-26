---
name: local-model-runners
kind: piece
realm: tools
status: tried
proven_by: Pi workers on one NVIDIA 24 GB Windows PC
description: Local model runners for Pi workers and sessions on the user's own machine: llama.cpp (maintained recipe, Qwen3.8-27B) vs Ollama, LM Studio, vLLM; how the context is sized.
---

## Pick it when

- A model should run on the user's own machine: data stays local, no API spend. Pi workers or sessions talk to it
  over an OpenAI-compatible endpoint.
- The machine has one NVIDIA card with enough video memory (the fit decides; a 24 GB card is the measured case).
- Below the floor, or a machine that is not one NVIDIA card: an API model, or the plain setup by hand (see Lessons and
  Instead).

### Sinter's recipe

Dated 2026-12; one 24 GB NVIDIA card on Windows. Check for a newer llama.cpp build first; re-run a long tool-call
test before moving off the tested build.

- Runner: llama.cpp, a numbered release (`bNNNNN`). GitHub's "latest" release has no binaries; numbered ones do.
  NVIDIA: `llama-bNNNNN-bin-win-cuda-<v>-x64.zip` plus `cudart-llama-bin-win-cuda-<v>-x64.zip`; sha256 from the
  release's asset digests. Driver only, no CUDA Toolkit. Tested build: b12971 (CUDA 13.5), 2026-12.
- Model: Hugging Face `unsloth/Qwen3.8-27B-GGUF`, file `Qwen3.8-27B-UD-Q4_K_XL.gguf` (Unsloth Dynamic V3.1),
  17,659,407,264 bytes, sha256 `2a5f3565f39cf885103da591182c1266da64745737b42b452fd3e675369f1211`. Unsloth
  re-uploads under the same name: take size and sha256 from the repo's file page (LFS oid) and compare.
- Server argv (a JSON list in the start file; the first element is the server program, a full path
  `<localRoot>/<runner subfolder>/llama-server.exe`):

  ```
  <program> -m <model file> --alias <id> --host 127.0.0.1 --port <port> --api-key-file <key file>
  -c 131072 -ngl 999 -fa on -ctk q8_0 -ctv q8_0 --jinja --parallel 1 --no-webui -lm none
  --temp 1.0 --top-p 0.95 --top-k 20 --min-p 0 --presence-penalty 0 --repeat-penalty 1.0
  ```

  `{keyFile}` in the start file = the key file path setup fills in. `-c` is the most the fit tries; `--parallel 1`
  because llama.cpp splits `-c` over its slots.
- Pi entry: the whole `--pi-file` JSON object. `--pi-file` replaces setup's default object (`api`
  `openai-completions`, `authHeader` true, one model with only the alias), so a file with just a models list loses
  `api` and `authHeader`. Tested on one PC, 2026-12-07:

  ```json
  {"api": "openai-completions", "authHeader": true,
   "models": [{"id": "<id>", "name": "<display name>", "contextWindow": 131072, "maxTokens": 8192,
               "reasoning": true, "input": ["text"],
               "compat": {"thinkingFormat": "qwen-chat-template", "supportsDeveloperRole": false}}]}
  ```

  `id` = the alias. `contextWindow` is rewritten by `--fit` (the number here is a placeholder), never set by hand.
  `baseUrl`, `apiKey` and `cost` are setup's own: never in the file (setup refuses a different `baseUrl`/`apiKey` or a
  cost above 0).
- Setup lines (verify flags with `-h` on each verb first; `<name>` = provider name, `<A>` = the runner's or model's
  folder name, `<localRoot>` = Sinter's local folder). All of these run in the owner's terminal only, a session never
  runs them; fetch holds the terminal until done and a re-run resumes:

  ```
  sessions.py pi local fetch --name <A> --url <runner zip url> --sha256 <hex> --companion-url <cudart zip url> --companion-sha256 <hex>
  sessions.py pi local fetch --name <A> --url <model url> --sha256 2a5f3565f39cf885103da591182c1266da64745737b42b452fd3e675369f1211 --to <drive or folder>
  sessions.py pi local setup <name> --mode on-demand --alias <id> --base-url http://127.0.0.1:<port>/v1 --start-file <file> --pi-file <file> --fit
  sessions.py pi models add <worker> --model <name>/<id>
  ```

  `pi models add` for a local model defaults thinking to off: the recipe's level for workers (see Lessons).
  The runner zip and the cudart zip are one fetch: the companion's files land beside `llama-server.exe` in
  `<localRoot>/runners/<A>` (one folder per build; fetch unzips only into an empty folder). Without the cudart files the
  runner falls back to the processor and `--fit` refuses ("did not load onto the graphics card"). `--to <drive or
  folder>` with `--name` puts the model in `<folder>/sinter-models/<A>/`; the start file's `-m` names that file.
  Optional on fetch: `--context N` and `--memory-gb N` for the pre-download check below. Show the user the size first
  (the model is 17.7 GB).
- Pre-download check: fetch refuses before downloading a model that will not fit. Need = model file GiB x `kvFactor` +
  `contextGbPer32k` x context / 32768. Context = `contextFloor` when `--fit` will measure (one measurable card), else
  the context asked. A unified-memory machine's budget uses `unifiedShare` of its memory. The keys live in
  `pi/local-limits.json`.
- Agent fit: a model that loads can still fail as a worker; `sessions.py pi smoke NAME` runs the agent task test.

## Pros

- llama.cpp: the fullest tool-call and reasoning handling of the runners compared (`--jinja`, `--reasoning-format`
  splitting reasoning from content, JSON-schema output); binds 127.0.0.1 by default, key by file; sleep-idle and unload
  endpoint in router mode; fastest on one NVIDIA card in the sources read (a 4090 does ~120 t/s on a 30B-A3B Q4 with
  flash attention and q8_0 KV; sources vary widely).
- Native Windows: a zip of binaries, no installer, no service; Sinter starts and stops the server on demand.
- One server, any runner: `--start` takes any command that serves an OpenAI-compatible endpoint, so another runner
  plugs in without changing Pi's side.
- Qwen3.8-27B is dense and hybrid-attention: only 16 of 64 layers hold KV, so context is cheap (~39 KiB/token at q8_0).
  Measured 352 consecutive tool calls at 131,072 context without an early stop.

## Cons

- Needs a pinned build and re-tests on upgrade: Qwen tool-call parsers regressed between llama.cpp builds in the
  issues read (arguments as object, tool calls inside reasoning, calls returned as text).
- 27B at Q4 is 17.7 GB: video memory sets the floor; below it there is no local option, only an API model.
- Generation ~35 t/s on a 4090; a changed history prefix re-processes the whole prompt (minutes at 100K+), which can
  trip a client timeout.
- Host commit charge of 17-28 GB with the model resident (~6 GB working set) on a 32 GB PC: heavy with other programs.
- Windows: no native vLLM; unified-memory machines are not covered by the fit (see Lessons).

Compared (web research 2026-12, not all re-tried here):

| Runner | Fit | Weakness |
|---|---|---|
| llama.cpp | the recipe above | pin per build; no service (Sinter starts it) |
| Ollama | simple installer and tray; Anthropic-compatible endpoint too | slower than llama.cpp on a MoE in one blog's test; parser mapping issues for some Qwen versions; no API key |
| LM Studio | easy JIT load and TTL unload; llama.cpp underneath | thinner tool-call docs; no auth by default |
| vLLM | strong on Linux with CUDA | no official native Windows build (community fork, or WSL2/Docker) |

Others (SGLang, MLX on Apple, anything OpenAI-compatible): through `--start`; not proven.

## Lessons

General lessons first; measured lines sit under the profile they were measured on (`### <GPU class>, <memory band>`).
Rule: re-check an old lesson before trusting it: builds, drivers and models move. Profile lines are dated.

- What decides the size: `--fit` loads the model with the context asked (`-c`) and measures the card's video-memory
  footprint; if what is left would be under `vramReserveGb`, it loads at `contextFloor`, estimates the largest context
  that stays above the reserve from the footprint's slope (a second trial load when the first points do not give
  one), rounds down to `contextStep`, and verifies that size by a load. It refuses to measure when other programs hold
  more than `othersVramMaxGb`. The keys live in `pi/local-limits.json` (`diskFloorGb` is fetch's disk check).
- Reading its refusals: only "cannot run ... use an API model" means below the floor. A named start failure
  (`did not start ... for a reason other than memory`, "did not load onto the graphics card") is a setup error: the
  refusal shows the failed start's log tail; fix the model file, the runner's files or a flag, then rerun. "GPU held" =
  exit 75: another program holds the card, run again. Nothing is written on any refusal.
- Below the floor the fit answers none: use an API model; never a smaller context than the floor.
- No NVIDIA card reader, unified memory (Apple, shared-memory PCs) or two or more cards: the fit does not read them
  and setup falls back to the plain path; not maintained here: a smaller `-c` by hand, else an API model.
- The old 40K context cap came from a llama.cpp issue about another model (Qwen3-Coder-Next on Vulkan, closed): not
  a Qwen3.8 limit. Qwen's agentic runs used 256K and its card advises keeping at least 128K to preserve thinking.
- Setup's own footprint reading is a drop in free video memory during load: it under-reads when other programs release
  memory at the same time (a game editor open measured 14.4 GiB against ~17.6 GiB real). The fit verifies by a
  fresh load and falls back to a verified size.
- Server sampling default `min-p` is 0.05 unless set: the recipe passes `--min-p 0`. The GGUF carries temp, top-p and
  top-k; Qwen's thinking setting is temp 1.0, top-p 0.95, top-k 20, presence 0, repeat 1.0.
- KV type: q8_0 for both K and V (mixed types fall to a slow path on CUDA); q4_0 hurts tool calling per llama.cpp's
  docs. One unconfirmed report of q8_0 decoding slower than f16 on this GPU family: A/B on the target card.
- Known issues, 2026-12-07 (issue text, mostly not reproduced here): silent EOS at some very long prompts (past ~96K,
  unfixed, non-monotonic); a tool call returned as content with `finish_reason: stop`; stray `<think>` after a
  complete turn gives HTTP 500; Windows long sessions can die on "bad allocation" from context checkpoints (`-cram 0`
  and a larger pagefile help); the Qwen template raises 500 on a system message mid-chat. A tool schema with root
  `properties` plus `oneOf` returns only an empty call. Log per request: finish reason, completion tokens, whether
  `tool_calls` is present, whether content holds `<tool_call>` or `<function=`; classify each early stop before blaming
  the model.
- Local runner docs mention more than the recipe uses (MTP speculative decoding for extra speed, 1-2 GB more video
  memory): untested here.

### 24 GB dedicated VRAM (RTX 4090 class), 32 GB RAM

Measured on one Windows PC, 2026-12.

- Measured 2026-12-07 (RTX 4090 24,564 MiB, desktop idle 565 MiB, b12971, UD-Q4_K_XL, q8_0 KV): free video memory
  with the server up: 40K 5.8 GiB, 64K 4.9, 96K 3.7, 128K 2.5. At 128K about 2.5 GiB stays free: one load, no
  step down on a 24 GB card.
- `-lm none` (no memory-mapped load): default mmap load held a 16 GB working set and left 0.3 GB of RAM free; `-lm
  none` held 1.25 GB working set, 14.5 GB free (2026-12-05).
- Speed on the 4090 (2026-12-05, 3,706-token prompt): prompt 2,300 t/s, generation ~35 t/s. A Pi task (add a
  function, a refusal and two tests, run them) finished in 27 s over 6 turns.
- Thinking: Pi with `thinkingFormat: "qwen-chat-template"` sends only `enable_thinking` (on or off) and replays past
  reasoning each request; any level but off runs the model's default (highest). Bounded tasks at 128K, 8 tasks x2:
  off 16/16 (20 s mean), low 16/16 (49 s, low sent by hand, not by Pi), on 15/16 (56 s, one stop on length) ->
  workers thinking off (2026-12-07).
  Without `reasoning` and `compat` in the Pi entry, Pi sends no thinking setting and the model thinks at maximum.

## Proven by

- Pi workers on one Windows PC with an RTX 4090 (24 GB): trial builds and a Pi task completed 2026-12-05; 352 consecutive
  tool calls at 131,072 context in three runs, peak 121K, no early stop, no leaked call, no 500 (2026-12-07): days of
  use, not weeks.
- Other runners: web documentation only, nothing installed or run here.

## Instead

- An API model: no NVIDIA card or several, below the floor, or a task longer than local speed allows.
- Ollama or LM Studio: a user who wants a GUI and accepts slower tool calls; add through `--start`.
- vLLM: a Linux CUDA machine.
