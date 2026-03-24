# Skill Vault MCP Server

This vault now includes a local MCP server for frontend and design retrieval.

Primary configs are already wired in:

- VS Code: `.vscode/mcp.json`
- OpenCode: `opencode.json`
- Global installer: `install_global_mcp.sh`

## What it exposes

- `skillvault_search` - hybrid search with vector recall and reranking
- `skillvault_search_only` - compact top-k summaries for search-then-fetch flows
- `skillvault_fetch` - fetch a full document or section
- `skillvault_list` - browse docs by family, topic, platform, quality, or source root
- `skillvault_learn` - add new markdown knowledge into `learned/`
- `skillvault_assess` - run the quality scoring pipeline
- `skillvault_reindex` - rebuild manifest, vector index, and optional assessment data

It also exposes MCP resources:

- `skillvault://manifest`
- `skillvault://quality-report`
- `skillvault://doc/{doc_id}`

It also exposes an MCP prompt:

- `skillvault_meta_skill`

## Runtime strategy

- Preferred always-on runtime: Dockerized HTTP MCP server
- Fallback local runtime: Python `stdio` MCP server
- Packaged runtime: Docker image for both modes
- Ollama is expected to run outside the container and be reachable through `OLLAMA_BASE_URL`

## Local setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python skill_vault.py build --profile quality
.venv/bin/python skill_vault_mcp.py --transport stdio
```

## Global installation

Install the native stdio MCP entry into global VS Code and OpenCode config:

```bash
./install_global_mcp.sh
```

Dry-run the merge first:

```bash
./install_global_mcp.sh --dry-run
```

Install Docker/HTTP-backed global entries instead:

```bash
./install_global_mcp.sh --http
```

Start the HTTP service manually:

```bash
./scripts/skillvault-http.sh
```

Healthcheck the running HTTP endpoint:

```bash
./scripts/skillvault-healthcheck.py --url http://127.0.0.1:38000/mcp
```

Install it as a WSL user service so it starts automatically with your user session:

```bash
./scripts/install-skillvault-http-service.sh
```

The HTTP startup path also starts a watcher container that rebuilds the index after markdown changes in the vault or `learned/`.

Remove the user service:

```bash
./scripts/uninstall-skillvault-http-service.sh
```

Remove the installed global entries:

```bash
./install_global_mcp.sh --remove
```

## Docker setup

Build the image:

```bash
docker build -t skill-vault-mcp:latest .
```

Run it as a local stdio MCP server:

```bash
docker run --rm -i \
  --add-host=host.docker.internal:host-gateway \
  -e SKILL_VAULT_ROOT=/app \
  -e OLLAMA_BASE_URL=http://host.docker.internal:11434 \
  -v "$PWD:/app" \
  skill-vault-mcp:latest
```

Or use Compose, which also starts a dedicated Qdrant service for concurrent access:

```bash
docker compose up -d qdrant
docker compose run --rm -T skillvault-mcp-stdio
```

Run it as a streamable HTTP MCP server:

```bash
docker run --rm -p 38000:8000 \
  --add-host=host.docker.internal:host-gateway \
  -e SKILL_VAULT_ROOT=/app \
  -e OLLAMA_BASE_URL=http://host.docker.internal:11434 \
  -v "$PWD:/app" \
  skill-vault-mcp:latest --transport streamable-http --host 0.0.0.0 --port 8000
```

Compose variant:

```bash
docker compose up skillvault-mcp-http
```

The remote HTTP endpoint is:

```text
http://127.0.0.1:38000/mcp
```

## Client examples

- VS Code config: `examples/vscode.mcp.json`
- OpenCode config: `examples/opencode.json`

## Notes

- Learned docs are stored in `learned/`
- Native/local vector storage lives in `.skills-cache/qdrant`
- Docker Compose uses a separate `qdrant` service so multiple clients do not fight over the local Qdrant lock
- Manifest lives in `skills-manifest.json`
- Current quality report lives in `.skills-cache/quality-report.json`
- The server writes no logs to `stdout`; MCP protocol traffic stays clean
- The intended client flow is: `search -> choose -> fetch`, not "dump every skill into context"
- `AGENTS.md` encodes that meta-skill workflow for clients that read repository instructions
