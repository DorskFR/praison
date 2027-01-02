APP ?= praison

# Local, gitignored overrides (registry, tags, credentials…)
-include .env.local

REPOSITORY_NAME ?= praison
IMAGE_TAG ?= v$(shell sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)
TESTS ?= ./tests
SRC = ./$(APP) $(TESTS) ./scripts
PYTHON ?= uv run python
DEMO_PORT ?= 24601
TRIVY_IMAGE ?= aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} \;
	find . -type d -name .cache -prune -exec rm -rf {} \;
	find . -type d -name .mypy_cache -prune -exec rm -rf {} \;
	find . -type d -name .pytest_cache -prune -exec rm -rf {} \;
	find . -type d -name .ruff_cache -prune -exec rm -rf {} \;
	find . -type d -name venv -prune -exec rm -rf {} \;

lint:
	$(PYTHON) -m ruff check $(SRC)
	$(PYTHON) -m ruff format --check $(SRC)
	$(PYTHON) -m mypy --cache-dir .cache/mypy_cache $(SRC)

lint/fix:
	$(PYTHON) -m ruff check --fix-only $(SRC)
	$(PYTHON) -m ruff format $(SRC)

run:
	$(PYTHON) -m $(APP)

setup:
	uv sync

test:
	$(PYTHON) -m pytest --rootdir=. -o cache_dir=.cache/pytest_cache $(TESTS) -s -x -v $(options)

gate:  ## What the push hook runs. Skipped when this exact tree already passed
	@$$(command -v gate-once && echo --) make --no-print-directory gate/all

gate/all:
	$(PYTHON) -m mypy --cache-dir .cache/mypy_cache $(SRC)
	$(PYTHON) -m pytest --rootdir=. -o cache_dir=.cache/pytest_cache -q $(TESTS)
	cd web && npm run --silent check && npm run --silent lint && npm run --silent test

docker/build:
	docker build --platform linux/amd64 -t $(REPOSITORY_NAME):$(IMAGE_TAG) .

docker/push:
	docker push $(REPOSITORY_NAME):$(IMAGE_TAG)

docker/release: docker/build docker/push

docker/run:
	docker compose up --build

web/build:
	cd web && npm ci && npm run build

demo: web/build
	$(PYTHON) scripts/demo.py $(DEMO_PORT)

screenshots:
	node scripts/screenshots.cjs http://127.0.0.1:$(DEMO_PORT) docs/assets

scan:
	docker run --rm -v $(HOME)/.cache/trivy:/root/.cache/trivy -v $(CURDIR)/uv.lock:/src/uv.lock:ro $(TRIVY_IMAGE) \
		fs --scanners vuln --exit-code 1 /src
	docker save -o .cache/image.tar $(REPOSITORY_NAME):$(IMAGE_TAG)
	docker run --rm -v $(HOME)/.cache/trivy:/root/.cache/trivy -v $(CURDIR)/.cache/image.tar:/image.tar:ro $(TRIVY_IMAGE) \
		image --scanners vuln --exit-code 1 --input /image.tar; rc=$$?; rm -f .cache/image.tar; exit $$rc
	@$(MAKE) -s scan/list-age

# Trivy takes an expired list without a word and finds nothing newer in it.
scan/list-age:
	@day=$$(sed -n 's/.*"UpdatedAt":"\([^T]*\).*/\1/p' $(HOME)/.cache/trivy/db/metadata.json); \
		age=$$((($$(date +%s) - $$(date -d "$$day" +%s)) / 86400)); \
		[ $$age -lt 2 ] || echo "WARNING: vulnerability list $$age days old ($$day): what became known since then is not found" >&2

.PHONY: $(shell grep --no-filename -E '^([a-zA-Z_-]|\/)+:' $(MAKEFILE_LIST) | sed 's/:.*//')
