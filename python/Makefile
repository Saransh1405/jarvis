run:
	uvicorn jarvis_ai.api.main:app --host 0.0.0.0 --port 8000 --reload

test:
	pytest tests/ -v

# Token benchmark. `make bench-dry` is free; `make bench LABEL=baseline` spends real tokens.
bench:
	python -m jarvis_ai.bench --label $(LABEL)

bench-dry:
	python -m jarvis_ai.bench --stub --out /tmp/jarvis-bench-dry.json

.PHONY: run test bench bench-dry
