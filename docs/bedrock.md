# The AI on Amazon Bedrock

The copilot, the AI explanations and the catalogue agent can use Amazon Bedrock's OpenAI-compatible Chat
Completions API instead of Ollama. Ollama remains the default; nothing changes unless `AI_PROVIDER=openai` is set.

## 1. In the AWS console

1. Pick a region that serves the model on the `bedrock-mantle` endpoint. Qwen3 Coder 30B A3B is served in-region
   in, among others, `us-east-1` and `ap-south-1` (Mumbai).
2. Bedrock console > **API keys**: create a long-term API key. The key's IAM identity needs
   `bedrock-mantle:CreateInference` (and permission to list models, which the status check uses).
3. If the console asks for model access, request access to **Qwen3 Coder 30B A3B Instruct** in that region.

## 2. On the server (environment variables)

| Name | Value |
|---|---|
| `AI_PROVIDER` | `openai` |
| `LLM_BASE_URL` | `https://bedrock-mantle.<region>.api.aws/v1` |
| `LLM_API_KEY` | the Bedrock API key |
| `AGENT_MODEL` | `qwen.qwen3-coder-30b-a3b-instruct` |

`AI_MODEL` falls back to `AGENT_MODEL`, so one model serves every AI feature. `OLLAMA_URL` and `OLLAMA_API_KEY`
are not used in this mode. Keep the key out of the repository (an `.env` file read by Docker, the host's
secret store, or Render's Environment page).

## 3. Check it

`GET /api/ai/health` and the agent status line should show `"provider": "openai"` and the model as ready. A quick
manual test:

```
curl -s "$LLM_BASE_URL/chat/completions" -H "Authorization: Bearer $LLM_API_KEY" -H "Content-Type: application/json" \
  -d '{"model":"qwen.qwen3-coder-30b-a3b-instruct","messages":[{"role":"user","content":"Say OK"}],"max_tokens":5}'
```

## Notes

- Price (December 2026 list price): about $0.15 per million input tokens and $0.60 per million output tokens.
- AWS lists this model as Legacy with an end-of-life date of 30 March 2027; plan the next model before then. Any
  other Bedrock model with tool calling works by changing `AGENT_MODEL` only.
- If the model rejects JSON mode (`response_format`), the app retries without it; the prompts already ask for JSON.
