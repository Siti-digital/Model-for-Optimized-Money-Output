# MOMO (Model for Optimized Money Output): Handoff state on 3 Dec 2026

Read this first when continuing on a new machine or in a new Claude session.

## Where things run

| Piece | Where | Notes |
|---|---|---|
| **Azure VM (new home)** | https://172-198-75-128.sslip.io · `azureuser@172.198.75.128` | Ubuntu 24.04, Standard_B2s, India South Central, resource group `momo-rg`. Docker Compose in `~/momo` on the VM: `app` (this repo's Dockerfile) + `caddy` (HTTPS). Restarts by itself. |
| Render site (old) | https://momo-ggbn.onrender.com (service `srv-dburd1gm7kps73d96gk0`) | Deploys from `origin` (github.com/Siti-digital/Model-for-Optimized-Money-Output). Its ENGINE_URL / OLLAMA_URL point at a Cloudflare quick tunnel to the college GPU machine; **it stops working when that machine is off**. |
| College GPU machine (old) | `scripts/start_engine_machine.sh` | Engine on :8765, Ollama gateway on 127.0.0.1:11500, quick tunnel; the script also updates Render. |
| Database | Neon Postgres | Shared by the VM, Render and the GPU machine (same clients and runs). Connection string: Neon dashboard → project → Connect. Never commit it. |

The VM's settings are in `~/momo/.env` on the VM (mode 600): DATABASE_URL, OLLAMA_URL=https://ollama.com,
OLLAMA_API_KEY, AGENT_MODEL. The VM was built from commit 89bffff plus the Dockerfile fix below.

## Open problems, in order

1. **AI on the VM does not work yet.** The Ollama Cloud account has no API usage on the free plan: every model answers
   HTTP 402 "Add usage credits or subscribe"; `qwen3-coder:480b` was retired in July 2026 (AGENT_MODEL is now
   `gpt-oss:120b`). Options: (A) buy Ollama Cloud credits, nothing else to change; (B) point the VM at the GPU
   machine's gateway (still depends on that machine); (C) add an OpenAI-compatible provider (GitHub Models from the
   Student Pack, Gemini free tier, Groq): `src/ai/llm.py` and `src/agent/graph.py` only speak the Ollama API today, so
   this needs a small adapter (e.g. `langchain-openai`) and a copilot re-test. Recommended: C (free, independent).
2. **No login.** Anyone with a URL can open the client book; bots already scan the VM. Add advisor accounts (or at
   least one shared password) before sharing the VM address.
3. **Pick one live site.** Once AI works on the VM, retire Render and the GPU machine, or point Render at the VM.
4. The 2000-02 crisis replay lists 79 funds "without history", including EQ: the history source probably maps them
   to tickers that start later. Engine data, not checked yet.
5. Benchmark follow-up: the external benchmark (`data/benchmark/external/`, report in
   `external_benchmark_report.md`) found 7 complete and 16 partial client/plan pairs. Our engine's equity share and
   success probabilities differ a lot from the published plans; investigate the market assumptions and the ranking
   before generating the 1,000 synthetic clients. The downloaded source PDFs (`_work/`, 42 MB) are not in git.

## Rules the owner set

- Do not change the eight engine steps (src/pipeline_trace.py stages, engine, evaluator) without asking.
- Commit and push only when asked. Never commit `.env`, database or API keys.
- The repo is public under `Siti-digital/Model-for-Optimized-Money-Output`. `jilsnshah/momo` is behind and unused.
- Wants it "industrial ready": check every page with the copilot open as well as closed.

## Gotchas found on the way

- Azure for Students allows only some regions (here: indiasouthcentral, indonesiacentral, koreacentral,
  polandcentral, uaenorth) and has 0-core quota for many VM families; `scripts/azure_create_vm.sh` handles regions,
  the fast loop in the chat history tried sizes one by one.
- The university blocks `az login` from other machines (conditional access); use Azure Cloud Shell in the portal.
- Inside the python:3.12-slim image, OpenSSL 3.5's post-quantum key share makes the TLS ClientHello too big for the
  path from Azure India South Central to pypi.org, so pip hangs. The Dockerfile now sets classic TLS groups
  (`OPENSSL_CONF`), see the comment there.

## Getting set up on a new PC

1. `git clone git@github.com:Siti-digital/Model-for-Optimized-Money-Output.git` (or https), then `python3 -m venv` + `pip install -r requirements.txt`, and `cd web && npm ci`.
2. Database: put `DATABASE_URL=...` from Neon in `~/.config/momo/database.env` (chmod 600) for local runs.
3. SSH to the VM: make a key (`ssh-keygen -t ed25519 -f ~/.ssh/momo_azure`), then in Azure Cloud Shell add it:
   `az vm user update -g momo-rg -n momo-vm -u azureuser --ssh-key-value "<contents of the .pub file>"`.
   (Cloud Shell's own key `~/.ssh/id_rsa` already works: `ssh azureuser@172.198.75.128` from Cloud Shell.)
4. The VM's docker-compose.yml, Caddyfile and an env.example are in `deploy/azure/`. Update the VM after a code change: from the repo, `git archive --prefix=momo/ HEAD | ssh azureuser@172.198.75.128 'tar xf -'`
   (keeps the VM's .env, Caddyfile and docker-compose.yml), then on the VM `cd momo && docker compose up -d --build`.
5. Render CLI (only while Render is used): `render login`.
