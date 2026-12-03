# Cache-Hit-Rate Playbook · Operit & DSH

**English** · [简体中文](README.zh-CN.md)

> A measurement-driven guide plus ready-to-use skills for prompt-cache hygiene, conversation
> hand-off and UI-tree pruning — for **Operit** (original) and **DSH / dsh-go** (DeepSeek Harness, since v0.2.0).
>
> It answers one question honestly: **"my cache hit rate looks low — is that actually a problem?"**
> (Short answer: usually not; and here is how to tell, what really costs you, and what to do.)

**Contents:** [What this is](#what-this-is) · [DSH edition](#dsh--dsh-go-edition) · [Key findings](#key-findings-all-measured) · [Layout](#repository-layout) · [Install](#installation) · [Usage](#usage) · [Optional automation](#optional-scheduled-patrol-with-the-workflow-package) · [Limitations](#limitations--caveats) · [FAQ](#faq) · [Disclaimer](#disclaimer) · [License](#license)

---

## What this is

A small, dependency-free toolkit derived from a real investigation on Operit (Android AI agent):

| Item | What it does |
|---|---|
| `skills/conversation_handoff/` | Decides **when a conversation should be summarized and migrated**, with a 7-section lossless hand-off template, self-filtering rules and a verification checklist |
| `skills/android_ui_automation/` | Rules for safe UI automation: **never use `detail=full`**, prune UI trees before reasoning, plus prompt-prefix hygiene principles |
| `scripts/context_gauge.py` | Reads the Operit `room_db` **backup** and reports per-conversation window size, message count, `think` ratio, tool-call ratio and cache hit rate |
| `scripts/ui_prune.py` | Compresses a raw UI dump into an actionable anchor list (**measured: 40,501 B → 3,596 B, 91.1 %**) |

> **Note:** the `SKILL.md` files are written in Chinese, matching the platform's user base. Everything is plain text — a Skill is a *text asset*, not a program.

It also settles a myth: a widely-shared snippet claiming it "enables DeepSeek context caching" is **not needed** — DeepSeek's context caching is on by default, requires no code changes, is best-effort ("100 % hit rate is not guaranteed"), and entries expire after hours to days. That snippet additionally has a broken URL, a broken list index, and cites a "1024-token cache threshold" that does not exist in DeepSeek's API.

---

## DSH / dsh-go edition

Since **v0.2.0** the same methodology also ships for **DeepSeek Harness**, side by side with the Operit edition:

| | Operit | DSH / dsh-go |
|---|---|---|
| Data source | `room_db` backup | `$DSH_HOME/sessions/**/session.v4.jsonl.zstd` |
| Reader | `context_gauge.py` (Python) | `context_gauge.mjs` (Node stdlib, zero deps) |
| Window | `currentWindowSize` unreadable | `inputTokens + cacheReadTokens`, measured per step |
| Thinking metric | share of message text | total chars + second-half / first-half growth |
| UI control | Operit tools + `detail=full` | `mcp__phone__*`, `uiautomator dump` only when needed |

DSH also gets a native plugin, `dsh/dsh-go-plugin/local-cache-gauge`, showing the hit rate and context window above the composer, a per-turn note, and a gauge panel.

```bash
node dsh/skills/dsh_context_handoff/scripts/context_gauge.mjs
```

Details: [dsh/README.md](dsh/README.md) · [CHANGELOG.md](CHANGELOG.md)


## Key findings (all measured)

1. **A brand-new conversation's first request always has a 0 % hit rate.** That is arithmetic, not a fault. Judge a hit rate by the *trend inside one conversation*, never by a single request.
2. **A low overall rate usually comes from many short sessions**, not from one misbehaving feature. Measured on one account: long conversations sat at **94–99 %**, while short/one-off sessions sat at **75–89 %**.
3. **Prefix matching starts at the beginning**, therefore:
   - any change in the static prefix invalidates **everything after it**;
   - timestamps, UUIDs and random session IDs must **never** enter the system prompt or any static asset;
   - `user_id` must **never be random** — it is used for KVCache isolation, and random values shred the cache;
   - a random UUID in a **request header** is harmless; in the **prompt text** it breaks the prefix 100 % of the time.
4. **Sampling parameters cannot fix caching.** DeepSeek defaults to `thinking.type=enabled`, where `temperature` / `top_p` have no effect, and the API exposes **no `seed`**.
5. **Auto-summarization is a recurring cost — but only worth ~4–5 %.** Measured: the first request after a summary hit **51.97 %** vs **94.05 %** for regular requests (4.1× more uncached tokens). It is real but rarely the main cause; if you keep it, prefer the token-threshold trigger over the message-count trigger.
6. **Full UI trees are a hidden token sink.** `detail=full` is ~40 KB ≈ 10k tokens for a single screen; heavy apps reach 50k–120k tokens. Prune before reasoning — that is a 91.1 % reduction.
7. **`think` blocks grow with conversation length** (observed ratios rising 0 % → 26 % → 60 %+, with single messages exceeding 100k characters). Worse: **multiple `think` blocks inside one message break client-side folding**, so raw reasoning leaks into the message body. Root cause is in the client renderer — no data-layer flag exists. → **Hand off long conversations instead of pushing through.** On DSH, thinking-as-a-share-of-text is a misleading number (a healthy session measured 50K chars of thinking against a few hundred of visible text); use total thinking chars and the second-half / first-half growth instead.

---

## Repository layout

```
README.md                 # this file (English)
README.zh-CN.md           # Chinese translation
LICENSE                   # MIT
.gitignore
CHANGELOG.md

# Operit edition (original)
skills/
├── conversation_handoff/
│   ├── SKILL.md                     # hand-off policy: thresholds, template, filters
│   └── scripts/context_gauge.py     # analyzer (Python 3 stdlib only)
└── android_ui_automation/
    ├── SKILL.md                     # UI automation rules + prefix hygiene
    └── scripts/ui_prune.py          # UI dump → anchor list

# DSH / dsh-go edition (v0.2.0)
dsh/
├── README.md / README.zh-CN.md
├── skills/
│   ├── dsh_context_handoff/
│   │   ├── SKILL.md
│   │   └── scripts/context_gauge.mjs # reads DSH session logs (Node stdlib)
│   └── dsh_ui_anchors/
│       ├── SKILL.md
│       └── scripts/ui_prune.py
└── dsh-go-plugin/
    └── local-cache-gauge/           # native dsh-go plugin

# PAP sub-distribution: full-flow lab (see next section)
pap/                                 # 24 modules / 162 tests
├── docs/ARCHITECTURE.md             # layers L0–L5 + module inventory
├── docs/DEPENDENCY.md               # auto-generated import graph (67 edges)
├── errors/                          # six measured lessons (e01–e06)
└── acceptance.py                    # A-class acceptance: 4-section report
```

Dependency graph:

```
room_db backup (*.zip) ──▶ context_gauge.py ◀── conversation_handoff/SKILL.md
                                                └─produces─▶ <topic>-<date>.md

UI dump XML ──▶ ui_prune.py ◀── android_ui_automation/SKILL.md
```

---

## Sub-distribution: `pap/` — moved out

> **`pap/` now lives in its own repository: [agent-pap](https://github.com/renzehao2011-sys/agent-pap).**
>
> The `pap/` directory here is kept **frozen as a historical snapshot** (as of v1.2.4) and is
> no longer updated. For the current code, issues and releases, go to **agent-pap**.
> Its error archive moved to [error-dataset](https://github.com/renzehao2011-sys/error-dataset).

This repo does **one** thing: cache hit rate. `pap/` does **the whole chain**:
compile → route → execute → evidence → audit. Cache is just one segment of it
(see `pap/README.md` §0.2).

| | |
|---|---|
| **What** | An experiment on agent protocol: byte-frozen system prefix, three-zone envelope (META/DELTA/NOTE), `observe / act / verify` executor, claims ledger, seven-question audit |
| **Scale** | 24 modules, 162 tests green, 20 golden cases |
| **Graph** | `pap/docs/DEPENDENCY.md` — generated by scanning real imports, **not** design intent. Records 7 upward dependencies (e.g. `router(L1) ← pipeline(L5)`) |
| **Errors** | `pap/errors/` — six lessons, each costing a round: fake envelope, single-run pass rate, five-sample misclassification, audit never ran, golden defects, temperature hypothesis |
| **Packages** | Release [`pap-v0.9`](https://github.com/renzehao2011-sys/AgentCacheBoost/releases/tag/pap-v0.9): `pap-project.zip` / `pap-tests.zip` / `pap-errors.zip` |

Run it:

```bash
unzip pap-project.zip && cd pap-project
pip install -r requirements.txt
bash run.sh          # snapshot → router demo → selfcheck → 162 tests
```

---

## Installation

1. Copy **both** directories under `skills/` into Operit's Skill directory:
   `/sdcard/Download/Operit/skills/`
2. Verify the layout is `skills/<skill-name>/SKILL.md` (a Skill **must** be a folder containing `SKILL.md` — lowercase `skill.md` is also accepted). Then make sure the Skill's "AI visibility" toggle is enabled in the app settings.
3. Activate it when needed by having the agent call `use_package("<skill-name>")`.

> ⚠️ **Skills never run by themselves.** Only the `name` + `description` line (~40 tokens) sits permanently in the system prompt; the body is loaded only when the model explicitly calls `use_package`. "Automatic reminders" really means "the model happened to remember at the right moment."

**Requirements**

- Operit (Android) with agent / Skill support
- Python 3 — standard library only, no `pip install`
- `room_db` backups enabled in Operit (the analyzer's only data source)

Not the default backup location?

```bash
export OPERIT_BACKUP_DIR=<your backup dir>

# or point at a specific archive
python3 context_gauge.py --zip /path/to/room_db_backup_YYYY-MM-DD.zip
```

### DSH / dsh-go

```bash
# 1) skills
cp -r dsh/skills/dsh_context_handoff dsh/skills/dsh_ui_anchors "${DSH_HOME:-$HOME/.dsh}/skills/"

# 2) native plugin (the on-device engine uses the "web" profile)
P="${DSH_HOME:-$HOME/.dsh}/dsh-go/plugins/local-cache-gauge"
mkdir -p "$P" && cp -r dsh/dsh-go-plugin/local-cache-gauge/* "$P"/
node "${DSH_HOME:-$HOME/.dsh}/skills/dsh-go-plugin/kit/bin/check.mjs" "$P" --load
dsh plugin --profile web add "$P"
```

Restart the engine once afterwards (App → Engine): plugin code is read at load time. Requirements: Node ≥ 22.15 (built-in zstd), Python 3 for the UI pruner.

---

## Usage

```bash
# Whole-account check: list every conversation with a hand-off verdict
python3 skills/conversation_handoff/scripts/context_gauge.py

# Diagnose a single conversation
python3 skills/conversation_handoff/scripts/context_gauge.py --chat <title keyword>

# More rows / explicit archive
python3 skills/conversation_handoff/scripts/context_gauge.py --top 30
python3 skills/conversation_handoff/scripts/context_gauge.py --zip <archive>
```

Sample output:

```
verdict            window tok  msgs  think%  tools%   hit   title
suggest handoff        90,660    71   15.3%   26.8%  93.4%  <title>
strongly recommend     63,473   204   24.4%   25.5%  94.7%  <title>
15 conversations total, 10 flagged for hand-off.
```

**Default hand-off thresholds** (edit them directly in `SKILL.md`):

| Signal | Threshold |
|---|---|
| Active window `currentWindowSize` | ≥45K suggest · ≥75K strongly recommend |
| Message count | ≥100 remind · ≥200 strongly recommend |
| `think` share of message body | ≥18 % remind · ≥30 % strongly recommend |
| Tool-call messages | ≥30 % and the task is closed |
| Cache hit rate of that conversation | <85 % means an unstable prefix |

---

## Optional: scheduled patrol with the `workflow` package

You can build a timed patrol that checks conversations and writes a marker file, but know its limits first:

- **`currentWindowSize` is exposed by no tool at all** (neither the live database interface nor the backup), so a workflow can only judge **message count** (`extended_chat:list_chats` → `messageCount`). Window-size thresholds must be checked manually in the UI.
- Workflows have **no LLM node** (only trigger / execute / condition / logic / extract), so they can only do fixed numeric comparisons — no semantic judgement.
- If you don't want notifications, have the workflow write a marker file that the agent reads at session start.

---

## Limitations & caveats

- **Skills do not auto-execute**, do not run scripts by themselves, and do not write documents by themselves — every step requires the model to act.
- The analyzer reads **backups**, so it lags behind the current conversation (it prints the snapshot time). The live database lives in the app's private storage and is not readable without root.
- Token counts are **estimates** (Chinese ≈ 0.67 token/char, English ≈ 1 token / 3.8 chars).
- Operit's platform-side auto-memory has **no invalidation mechanism** and will accumulate stale facts; clean it manually.

---

## FAQ

**My hit rate shows ~75 %. Is something broken?**
Most likely not. Check whether that number is dominated by short/new conversations. Per-conversation trends are the meaningful signal.

**Do I need Operit for this?**
Yes — `context_gauge.py` parses Operit's `room_db` schema (`messages.cachedInputTokens`, `token_usage_records`). The *methodology* transfers to other agents; the script does not.

**Does this change any of my model settings?**
No. The analyzer is read-only and the Skills are text assets with no execution capability.

**Will the Skill remind me automatically?**
No. It surfaces as one line in the available-packages list, and only an explicit `use_package` call activates it. Treat it as a checklist the model can consult, not a scheduler.

---

## Disclaimer

Unofficial community notes, **not affiliated with or endorsed by Operit**. Setting names, tool names and paths may differ between app versions. Everything here is provided as-is, without warranty.

## License

[MIT](LICENSE)
