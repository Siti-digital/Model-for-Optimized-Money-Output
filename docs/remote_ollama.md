# Running the live site's agent and analyses on this PC

**Quick start:** `scripts/start_engine_machine.sh` starts the app (engine), the gateway and a quick tunnel, detached
from any terminal, and points the Render service at the tunnel (it needs the setup below once). Run it again after a
reboot. The live site sends analyses (`POST /api/run/start`, `GET /api/run/{job}`) through the gateway's `/engine/`
routes and the agent's model calls through its Ollama routes, both behind the same key.

# Running the catalogue agent on Render with this PC's GPU

Render has no GPU, so the deployed app calls the Ollama model on the GPU machine:

```
Render (OLLAMA_URL, OLLAMA_API_KEY) --HTTPS--> Cloudflare tunnel --> gateway 127.0.0.1:11500 --> Ollama 127.0.0.1:11434
```

- Ollama stays on `127.0.0.1` and has no authentication of its own; it is never exposed directly.
- `scripts/ollama_gateway.py` checks a bearer key, forwards only chat, generate, embeddings and the read-only
  model list (no pull, delete, create or push), streams tokens, and limits concurrent requests (one GPU).
- The tunnel makes an outbound connection to Cloudflare, so no router ports are opened.

## 1. The key

The gateway key lives outside the repository in `~/.config/momo/ollama_gateway.env` (mode 600):

```
OLLAMA_GATEWAY_KEY=<random, 32+ characters>
CLOUDFLARE_TUNNEL_TOKEN=<from step 4>
```

## 2. Gateway environment and cloudflared

```
python3 -m venv ~/.local/share/momo-gateway/venv
~/.local/share/momo-gateway/venv/bin/pip install httpx==0.29.0 starlette uvicorn==0.30.6
curl -sSL -o ~/.local/bin/cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
chmod +x ~/.local/bin/cloudflared
```

## 3. Try it (temporary URL)

```
set -a; . ~/.config/momo/ollama_gateway.env; set +a
~/.local/share/momo-gateway/venv/bin/python scripts/ollama_gateway.py &
~/.local/bin/cloudflared tunnel --url http://127.0.0.1:11500      # prints https://<random>.trycloudflare.com
curl -H "Authorization: Bearer $OLLAMA_GATEWAY_KEY" https://<random>.trycloudflare.com/api/tags
```

A quick tunnel's URL changes every time it restarts, so use it for testing only.

## 4. Stable hostname (for Render)

In the Cloudflare dashboard: Zero Trust → Networks → Tunnels → Create a tunnel (cloudflared). Give it a public
hostname such as `ollama.<your-domain>` pointing to `http://127.0.0.1:11500`, and copy the tunnel token into
`CLOUDFLARE_TUNNEL_TOKEN` in the env file. Then install both services so they start with the machine:

```
mkdir -p ~/.config/systemd/user
cp deploy/ollama-gateway.service deploy/ollama-tunnel.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now ollama-gateway ollama-tunnel
sudo loginctl enable-linger $USER      # keep them running when nobody is logged in
```

## 5. Render

In the Render service → Environment, set:

| Key | Value |
|---|---|
| `OLLAMA_URL` | `https://ollama.<your-domain>` |
| `OLLAMA_API_KEY` | the `OLLAMA_GATEWAY_KEY` value |
| `AGENT_MODEL` | `qwen3-coder:30b` |
| `ENGINE_URL` | `https://ollama.<your-domain>/engine` (analyses run on this PC) |
| `ENGINE_API_KEY` | the `OLLAMA_GATEWAY_KEY` value |

The agent's status line in the app then shows the model as reachable. To turn remote access off, stop the tunnel
(`systemctl --user stop ollama-tunnel`) or change the key.
