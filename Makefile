.PHONY: install run test lint triage gateway

install:
	pip install -e '.[dev]'

run:            ## web app on :8090 (needs the MCP servers from claimpilot-platform)
	uvicorn claimpilot_agent.app:app --reload --port 8090

triage:         ## CLI: make triage CLAIM=SIN-00000042
	@curl -s -X POST localhost:8090/api/triage -H 'content-type: application/json' \
	  -d '{"claim_id":"$(or $(CLAIM),SIN-00000042)"}' | python -c "import sys,json;print(json.load(sys.stdin)['note_markdown'])"

gateway:        ## LiteLLM gateway on :4000 (needs ANTHROPIC_API_KEY and LITELLM_MASTER_KEY)
	litellm --config gateway/litellm.yaml --port 4000

test:           ## rules, quote checks, guard, pipeline with fake MCP servers, web app
	pytest -q

lint:
	ruff check .
