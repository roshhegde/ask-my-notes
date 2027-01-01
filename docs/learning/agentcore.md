# Learning note: Amazon Bedrock AgentCore

*Step 5 of ask-my-notes. Runs locally on Floci for $0.*

## The concept in one minute

A chatbot answers one message. An **agent** works in a loop: it reads the request, decides whether it needs a **tool** (an API, a database, a search), calls it, reads the result, and repeats until it can answer. Running agents in production raises the same questions every time:

| Question | AgentCore part | In this repo |
|----------|----------------|--------------|
| Where does the agent code run, safely and at scale? | **Runtime**: hosts your agent container. Each user session gets its own isolated microVM, and you pay per second only while it's working. | `agent/` + `aws_bedrockagentcore_agent_runtime` |
| How does it remember the conversation? | **Memory**: stores events (turns) per actor and session. Short-term is raw turns; long-term extracts facts and summaries. | ask Lambda + `aws_bedrockagentcore_memory` |
| How does it find and call tools? | **Gateway**: turns existing APIs and Lambdas into tools over **MCP** (Model Context Protocol, the standard way agents discover and call tools). | `aws_bedrockagentcore_gateway` + target `ask_notes` |
| Who is the agent acting as? | **Identity**: a workload identity per agent, plus OAuth/API key vaults for third-party tools. | created automatically with the Runtime |

AgentCore also has Browser, Code Interpreter, Observability, and Policy. We skip those here.

## What we built

```mermaid
flowchart LR
  U[You: web page / curl] --> API[API Gateway HTTP API]
  API --> ASK[ask Lambda]
  ASK -- "1. ListEvents (last 3 turns)" --> MEM[(AgentCore Memory)]
  ASK -- "2. find matching notes" --> S3[(S3 index)]
  ASK -- "3. Converse + history" --> LLM[Bedrock / Ollama]
  ASK -- "4. CreateEvent (Q + A)" --> MEM
  AG[Agent in Runtime<br/>agent/app.py] -- "tool call: ask_notes" --> API
  GW[AgentCore Gateway<br/>MCP tool ask_notes] -. "invokes directly" .-> ASK
```

- **Memory (real on Floci).** The ask Lambda accepts a `session_id`, loads the last 3 question/answer pairs, and passes them to the model as chat history. We store the *plain question*, not the prompt with notes pasted in. Smaller events cost less, and the notes are fetched fresh every time anyway.
- **Runtime (fake on Floci).** `agent/app.py` follows the Runtime's container rules: port 8080, `GET /ping`, `POST /invocations`, linux/arm64 image, session id in the `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id` header. Floci registers the runtime but never starts the container. Invoking it returns `{"output":"yes"}`, so we run the same container ourselves with Docker.
- **Gateway (fake on Floci).** It's registered with a tool schema for `ask_notes`. On real AWS, an agent would list the Gateway's tools over MCP and the Gateway would invoke the Lambda with the tool arguments. The Lambda already handles both shapes: an HTTP event from API Gateway, or plain tool arguments from the Gateway.

## Why these choices

- **Memory in the Lambda, not only in the agent.** The web page gets follow-up questions too, without needing the agent. One place owns conversation history.
- **If Memory fails, still answer.** History is a nice-to-have. A Memory outage shouldn't take down answering, so errors are logged and the question is answered without history.
- **Stdlib agent, no framework.** Strands, LangGraph and AWS's `bedrock-agentcore` SDK all wrap the same `/invocations` contract. Writing it by hand shows what the platform actually needs. In a real project you would use a framework.
- **`AWS_IAM` Gateway auth.** Callers sign with AWS credentials, so there's no identity provider to set up. Use `CUSTOM_JWT` (Cognito, Okta) when end users call it directly.
- **Local-only by default.** `enable_agentcore` defaults to "only in the `local` workspace". That's a guardrail: a `terraform apply` on real AWS can't quietly create billable agent infrastructure.

## Trade-offs

| Choice | Gain | Cost |
|--------|------|------|
| AgentCore Runtime vs Lambda for the agent | Sessions up to 8 hours, a microVM per session, no 15-minute limit, CPU not billed while waiting on the model | More moving parts (ECR image, arm64 build); overkill for one-shot Q&A |
| Managed Memory vs a DynamoDB table | Built-in expiry, branching, optional long-term extraction, no schema to design | Vendor lock-in; $1/GB ingested with a 12 KB minimum per event |
| Gateway vs calling the API directly | One secure place for tools, discoverable over MCP, reusable by any agent | Another hop and another auth layer |
| Floci emulation | $0, fast, safe to break | Runtime and Gateway are control-plane only, so you can't test real agent or routing behaviour |

## Production view

- **Cost (real AWS, not deployed here):** Runtime arm64 $0.1276 per vCPU-hour + $0.0169 per GB-hour, per second, CPU free during I/O wait. Memory short-term $1.00 per GB ingested, $0.20 per GB read. Gateway $0.005 per 1,000 tool calls. A hobby workload is cents a month, but it needs an ECR image, so it stays off by default. Source: [AgentCore pricing](https://aws.amazon.com/bedrock/agentcore/pricing/).
- **Governance:** least-privilege IAM. The Lambda can only call `CreateEvent` and `ListEvents` on one memory ARN. The Gateway role can only invoke the ask Lambda. Events expire after 7 days (`agentcore_memory_days`). Everything is tagged. The agent container runs as a non-root user. The agent loop is capped at 3 tool calls, so it can't run up a bill.
- **Availability:** AgentCore is a regional managed service. We degrade gracefully when Memory is unavailable. The Runtime health check (`/ping`) lets AgentCore replace unhealthy sessions.
- **Scalability:** each Runtime session is its own microVM, and AgentCore scales them. Memory is partitioned by actor and session. Lambda and the HTTP API already scale, with throttling at 1 request per second to protect cost.

## What Floci fakes, and how to test the real thing later

| Feature | Floci 2.4 | To test for real |
|---------|-----------|------------------|
| Create/list runtimes, memory, gateways | Stored | same |
| Memory CreateEvent / ListEvents | **Stored and returned** | same |
| Memory long-term extraction | Not emulated | real AWS |
| InvokeAgentRuntime | Canned `{"output":"yes"}` | run `agent/` with Docker, or real AWS |
| Gateway MCP calls | Not routed | invoke the Lambda directly with tool args, or real AWS |
| Gateway target IAM credentials block | Not stored (Terraform skips it locally) | real AWS |

## Interview talking points

1. "I added Amazon Bedrock AgentCore to a serverless RAG app. **Memory** gives multi-turn conversations, **Runtime** hosts an agent container, and **Gateway** exposes my Lambda as an MCP tool."
2. "Each piece is a separate concern: *compute* (Runtime), *state* (Memory), *tools* (Gateway), *identity*. That's the same split you'd want in any agent platform."
3. "I designed for failure. If Memory is down, the app answers without history instead of failing."
4. "I controlled cost with guardrails: AgentCore is off on real AWS by default, memory expires in 7 days, I store compact events, and the agent loop is capped."
5. "I developed fully locally on an AWS emulator, and I know exactly what it fakes: the Runtime and Gateway are control-plane only. So I tested the agent container directly against the same contract AgentCore uses."
6. "Same Lambda, two entry points. HTTP from API Gateway and tool calls from the Gateway share one core function, so there's no duplicated logic."

**Likely follow-up questions**
- *Why not just use Lambda for the agent?* Lambda has a 15-minute limit and no per-session isolation. Agents can run long and hold session state, so Runtime fits better. For a quick one-shot answer, Lambda is fine.
- *Short-term vs long-term memory?* Short-term is the raw turns of one session. Long-term uses strategies (summaries, user preferences, semantic facts) to extract durable knowledge across sessions.
- *What is MCP?* An open protocol for agents to discover tools (`tools/list`) and call them (`tools/call`) in a standard way, so any MCP client can use any MCP server.
