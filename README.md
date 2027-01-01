# Ask My Notes: a low-cost serverless RAG chatbot on AWS

Upload your notes, ask questions, and get answers grounded in them, for well under $1 a month.

## How it works (the RAG idea in 30 seconds)

An LLM doesn't know what's in your notes. RAG (Retrieval-Augmented Generation) fixes that in two phases:

1. **Ingest (once per file):** split each document into small chunks, turn every chunk into an *embedding* (a list of numbers that captures its meaning), and store them.
2. **Ask (every question):** embed the question the same way, find the chunks whose numbers are closest (cosine similarity), and paste those chunks into the prompt so the model answers from them.

```
 upload ──► S3 notes/ ──► ingest Lambda ──► Titan embeddings ──► S3 index/
                                                                    │
 question ──► HTTP API ──► ask Lambda ──► embed + top-k search ◄────┘
                                │
                                └──► Nova Micro (or Claude Haiku) ──► answer
```

Why no vector database? OpenSearch Serverless costs about $175/month even when idle. For a few hundred chunks, loading the vectors into Lambda memory and doing the math in Python is instant and costs nothing extra.

## Build steps

| Step | What you add | What you learn |
|------|--------------|----------------|
| 1 (this one) | Terraform skeleton, $2 budget alarm, private S3 bucket | Terraform basics, cost guardrails |
| 2 | Ingest Lambda: chunking + Titan embeddings | Embeddings, S3 triggers, IAM least privilege |
| 3 | Ask Lambda + API Gateway HTTP API | Retrieval, prompt grounding, Bedrock calls |
| 4 | Tiny static web page | Putting it together |
| 5 | Amazon Bedrock AgentCore: Memory, Runtime, Gateway (local only) | Agent hosting, conversation memory, tools over MCP |

## Rough monthly cost (hobby use)

| Service | Why it's cheap | Est. / month |
|---------|----------------|--------------|
| Lambda | 1M requests + 400k GB-s free every month | $0 |
| API Gateway HTTP API | $1 per million requests | < $0.01 |
| S3 | a few MB of notes and vectors | < $0.01 |
| Bedrock Titan embeddings | fractions of a cent per document | < $0.05 |
| Bedrock Nova Micro | ~300 questions | < $0.10 |
| AWS Budgets | first 2 budgets free | $0 |

Nothing here runs when idle. Check current prices on the AWS pricing pages before you rely on these numbers.

## Prerequisites

- An AWS account and the AWS CLI configured (`aws sts get-caller-identity` works)
- Terraform 1.6 or newer
- Nothing to enable in Bedrock: Titan and Nova models switch on automatically the first time your account calls them.

## Deploy step 1

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars   # put your email in it
terraform init
terraform plan     # read it: you should see 3 resources to add
terraform apply
```

AWS Budgets emails you directly, so there's no subscription to confirm. To check that the budget exists, open Billing → Budgets in the console.

Try the bucket:

```bash
BUCKET=$(terraform output -raw notes_bucket)
aws s3 cp ../README.md s3://$BUCKET/notes/
aws s3 ls s3://$BUCKET/notes/
```

## Deploy step 2: ingest

Bedrock models are enabled automatically on first use, so just run:

```bash
cd infra
terraform apply          # adds the ingest Lambda, its IAM role, log group and S3 trigger
BUCKET=$(terraform output -raw notes_bucket)
aws s3 cp ../README.md s3://$BUCKET/notes/readme.md
sleep 20
aws s3 ls s3://$BUCKET/index/                       # readme.md.json should appear
aws logs tail /aws/lambda/ask-my-notes-ingest --since 5m
```

What happened: S3 fired an event, the Lambda split the file into ~1,000-character chunks that overlap by 150, sent each chunk to Titan, and saved the text plus a 256-number vector per chunk to `index/`. Download the JSON and look at it to see what an embedding looks like.

Only `.txt` and `.md` are supported for now. Each file is capped at 200 chunks so one huge upload can't run up a bill.

Run the unit tests locally with `cd lambdas/ingest && python -m pytest`.

## Deploy step 3: ask questions

Nova Micro switches on automatically the first time the ask Lambda calls it. Run:

```bash
cd infra
terraform apply          # adds the ask Lambda and an HTTP API
URL=$(terraform output -raw ask_url)
curl -s -X POST "$URL" -H 'content-type: application/json' \
  -d '{"question": "Why does this project avoid OpenSearch?"}'
```

You should get back JSON with an `answer` and the `sources` it used.

What happened: the Lambda embedded your question with the same Titan model, scored every stored chunk by cosine similarity (how closely two vectors point the same way), kept the top 4, and sent them to Nova Micro with instructions to answer only from those notes. That is the whole RAG idea.

Things to try:
- Ask something your notes don't cover. The model should say it doesn't know.
- Change `chat_model_id` in `terraform.tfvars` to a Claude Haiku model ID and compare the answers. Haiku costs more per question.
- Check token usage per question with `aws logs tail /aws/lambda/ask-my-notes-ask --since 10m`.

The API has no login, so it is throttled to 1 request per second and questions are capped at 500 characters. Don't share the URL publicly, and run `terraform destroy` when you're not using it.

Unit tests: `cd lambdas/ask && python -m pytest`.

## Step 4: a tiny web page

```bash
cd infra && terraform output -raw ask_url    # copy this
cd ../web && python3 -m http.server 8000     # leave running; Ctrl+C to stop
```

Open http://localhost:8000, paste the URL into the first box, ask a question, and press **Ask** (or Cmd+Enter). The page remembers the URL.

Why a local server instead of double-clicking the file? Safari blocks pages opened from disk (`file://`) from calling other websites. Serving from `localhost` avoids that. There's still no hosting and no cost: it works because the HTTP API allows cross-origin requests (CORS). Hosting it publicly with S3 + CloudFront is possible later, but anyone with the link could then spend your Bedrock budget, so that would need a login first.

## Run it locally for free (Floci + Ollama)

No AWS account, no Bedrock quota, $0. [Floci](https://github.com/floci-io/floci) emulates S3, Lambda, API Gateway and friends in Docker, and [Ollama](https://ollama.com) runs the AI models on your Mac. The same Terraform deploys to either one: the `local` workspace targets Floci, and the `default` workspace targets real AWS. Each workspace keeps its own state.

How the AI parts are swapped:
- **Embeddings:** locally, the Lambdas call Ollama's `nomic-embed-text` directly (`EMBED_BACKEND=ollama`), because Floci can't run Titan.
- **Answers:** the ask Lambda still calls Bedrock `Converse`. Floci forwards that call to Ollama's `llama3.2:3b` (see `local/compose.yaml`), so the Lambda code doesn't change at all.

**One-time setup**
1. Install and open [Docker Desktop](https://www.docker.com/products/docker-desktop/).
2. Install [Ollama](https://ollama.com/download), open it, then pull the two models (about 2.3 GB):
   ```bash
   ollama pull nomic-embed-text
   ollama pull llama3.2:3b
   ```

**Start and deploy**
```bash
docker compose -f local/compose.yaml up -d     # starts Floci on localhost:4566
cd infra
terraform init
terraform workspace new local                  # first time only; later: terraform workspace select local
terraform apply                                # about 24 resources, all local
```

**Try it**
```bash
source ../local/env.sh                         # this terminal's AWS CLI now talks to Floci
BUCKET=$(terraform output -raw notes_bucket)
aws s3 cp ../README.md s3://$BUCKET/notes/readme.md
sleep 30                                       # the first run pulls the Lambda image (~700 MB)
aws s3 ls s3://$BUCKET/index/
curl -s -X POST "$(terraform output -raw ask_url)" -H 'content-type: application/json' \
  -d '{"question": "Why does this project avoid OpenSearch?"}'
```
The web page works too: serve it (see step 4) and paste the local `ask_url`.

**Back to real AWS:** open a new terminal, then `cd infra && terraform workspace select default`.

**Stop:** `docker compose -f local/compose.yaml down`. Floci forgets everything when stopped, and the next `terraform apply` in the `local` workspace recreates it.

**If answers fail with a connection error to Ollama:** quit the Ollama app and run `OLLAMA_HOST=0.0.0.0 ollama serve` so Docker containers can reach it.

## Step 5: AgentCore (local, $0)

[Amazon Bedrock AgentCore](https://aws.amazon.com/bedrock/agentcore/) is AWS's managed platform for running AI agents. This step adds three of its parts on Floci. Read [docs/learning/agentcore.md](docs/learning/agentcore.md) first: it explains each part and what Floci fakes.

| Part | What it does here | Real on Floci? |
|------|-------------------|----------------|
| **Memory** | The ask Lambda saves each question and answer per `session_id` and sends the last 3 turns to the model, so follow-ups work | Yes, events are really stored |
| **Runtime** | Registers the agent in `agent/` as a hosted agent | Registered only; invoking it returns `{"output":"yes"}` |
| **Gateway** | Exposes the ask Lambda as an MCP tool called `ask_notes` | Registered only; it doesn't route calls |

AgentCore resources are only created in the `local` workspace. On real AWS they stay off unless you set `enable_agentcore = true`.

**Upgrade once** (this step moves the AWS provider from v5 to v6). Run these one at a time:
```bash
cd infra
terraform init -upgrade
terraform workspace select local
terraform apply
terraform output
```
You should see `agentcore_memory_id`, `agent_runtime_arn` and `gateway_id`.

**1. Memory: ask a question, then a follow-up.** Run these one at a time:
```bash
source ../local/env.sh
ASK=$(terraform output -raw ask_url)
curl -s -X POST "$ASK" -H 'content-type: application/json' -d '{"question": "Why does this project avoid OpenSearch?", "session_id": "demo1"}'
curl -s -X POST "$ASK" -H 'content-type: application/json' -d '{"question": "How much would it cost?", "session_id": "demo1"}'
```
The second answer knows "it" means OpenSearch. To see what Memory stored (needs AWS CLI 2.27 or newer, check with `aws --version`):
```bash
MEM=$(terraform output -raw agentcore_memory_id)
aws bedrock-agentcore list-events --memory-id "$MEM" --actor-id web-user --session-id demo1 --include-payloads
```
The web page does this for you: it remembers the `session_id` until you click **New conversation**.

**2. Runtime: call the hosted agent** (Floci's stub reply):
```bash
ARN=$(terraform output -raw agent_runtime_arn)
aws bedrock-agentcore invoke-agent-runtime --agent-runtime-arn "$ARN" --runtime-session-id demo-session-0000000000000000000001 --payload '{"prompt": "hi"}' --cli-binary-format raw-in-base64-out out.json
cat out.json
```
You'll see `{"output":"yes"}`. That's Floci. To run the **real** agent, start its container yourself, exactly as AgentCore would:
```bash
docker build -t ask-my-notes-agent ../agent
AGENT_ASK_URL=$(terraform output -raw ask_url | sed 's/localhost/host.docker.internal/')
docker run -d --name notes-agent -p 8080:8080 -e ASK_URL="$AGENT_ASK_URL" ask-my-notes-agent
curl -s localhost:8080/ping
curl -s -X POST localhost:8080/invocations -H 'content-type: application/json' -H 'X-Amzn-Bedrock-AgentCore-Runtime-Session-Id: demo1' -d '{"prompt": "What did I write about OpenSearch?"}'
```
The reply includes `steps`, showing the agent deciding to call the `ask_notes` tool and what it got back. Stop it with `docker rm -f notes-agent`.

**3. Gateway: look at the tool it exposes:**
```bash
GW=$(terraform output -raw gateway_id)
aws bedrock-agentcore-control list-gateway-targets --gateway-identifier "$GW"
```
The Gateway calls the ask Lambda directly with the tool arguments. You can do the same thing yourself:
```bash
aws lambda invoke --function-name ask-my-notes-ask --cli-binary-format raw-in-base64-out --payload '{"question": "What is this project?"}' gateway-style.json
cat gateway-style.json
```

## Teardown (do this whenever you're done for a while)

```bash
cd infra
terraform destroy
```

This deletes everything, including files in the bucket (`force_destroy = true`). Afterwards, run `aws s3 ls | grep ask-my-notes` to confirm nothing is left. Bedrock has no standing charges, so once you destroy there is nothing left to bill.
