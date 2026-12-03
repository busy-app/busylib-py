.PHONY: help install install-dev test test-cov lint typecheck quality format clean build upload docs docs-serve run-example proto-sync stock-assets

PROTO_REPO ?= https://github.com/busy-app/busybar-protobuf
PROTO_DIR ?= .cache/bsb-protobuf
PROTO_OUT_DIR ?= src/busylib/state_stream_proto
REF ?= origin/dev
# Pinned so the generated code keeps working with the lowest supported
# protobuf runtime (see pyproject.toml): gencode refuses older runtimes.
PROTOC ?= uvx --from grpcio-tools==1.74.0 python -m grpc_tools.protoc
PROTO_FILES = \
	state.proto \
	frame.proto \
	timer.proto \
	input.proto \
	error.proto \
	state/apps.proto \
	state/audio.proto \
	state/ble.proto \
	state/brightness.proto \
	state/device_name.proto \
	state/matter.proto \
	state/power.proto \
	state/timezone.proto \
	state/update.proto \
	state/wifi.proto \
	util/json.proto

ifneq (,$(filter run-example,$(firstword $(MAKECMDGOALS))))
RUN_EXAMPLE_GOALS := $(wordlist 2,$(words $(MAKECMDGOALS)),$(MAKECMDGOALS))
$(eval $(RUN_EXAMPLE_GOALS):;@:)
endif

# Default target
help:
	@echo "Available commands:"
	@echo "  install     - Install the package"
	@echo "  install-dev - Install in development mode with dev dependencies"
	@echo "  test        - Run tests"
	@echo "  test-cov    - Run tests with coverage"
	@echo "  lint        - Run lint checks over src, tests and examples (ruff + pyproject-fmt)"
	@echo "  typecheck   - Run pyright for src/busylib and tests"
	@echo "  quality     - Run full local quality gates (lint + typecheck + test)"
	@echo "  format      - Format code with ruff"
	@echo "  clean       - Clean build artifacts"
	@echo "  build       - Build package"
	@echo "  upload      - Upload to PyPI"
	@echo "  docs        - Build the documentation site into ./site"
	@echo "  docs-serve  - Serve the documentation locally with live reload"
	@echo "  proto-sync  - Pull proto schema from busy-app/busybar-protobuf and regenerate state stream Python files"
	@echo "  stock-assets - Refresh the asset counts in the stock assets guide from the firmware sources (FIRMWARE=, REF=, CHECK=1)"
	@echo "  run-example - Run example main module via uv (usage: make run-example <name> [args...])"

# Install package
install:
	pip install .

# Install in development mode
install-dev:
	pip install --editable .[dev]

# Run tests
test:
	uv run pytest -q

# Run tests with coverage
test-cov:
	uv run pytest -q --cov=src/busylib --cov-report=term --cov-report=html

# Run linting (same scope as the CI lint job)
lint:
	uv run ruff check src/busylib tests examples
	uv run ruff format --check src/busylib tests examples
	uv run pyproject-fmt --check pyproject.toml

# Run static typing checks
typecheck:
	uv run pyright src/busylib tests

# Run full quality gates
quality: lint typecheck test

# Format code
format:
	uv run ruff format .

# Clean build artifacts
clean:
	rm -rf build/
	rm -rf dist/
	rm -rf *.egg-info/
	rm -rf .pytest_cache/
	rm -rf .ruff_cache/
	rm -rf htmlcov/
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete

# Build package (requires build)
build: clean
	uv run python -m build

# Upload to PyPI (requires twine)
upload: build
	uv run twine upload dist/*

# Build the documentation site into ./site
docs:
	uv run --extra docs mkdocs build --strict

# Serve the documentation locally with live reload
docs-serve:
	uv run --extra docs mkdocs serve

# Refresh the counts in docs/guides/stock-assets.md from the firmware
# sources - not from a bar, which carries whatever its owner uploaded.
# Usage: make stock-assets FIRMWARE=../bsb-firmware [REF=origin/dev] [CHECK=1]
stock-assets:
	@test -n "$(FIRMWARE)" || (echo "FIRMWARE is empty - pass a bsb-firmware checkout" && exit 1)
	uv run --extra media python scripts/stock_assets_map.py --firmware "$(FIRMWARE)" \
		--ref "$(REF)" $(if $(CHECK),--check,)

# Regenerate protobuf models for status websocket stream support.
# By default this target keeps a local checkout in .cache/bsb-protobuf.
proto-sync:
	@test -n "$(PROTO_DIR)" || (echo "PROTO_DIR is empty" && exit 1)
	@test -n "$(PROTO_REPO)" || (echo "PROTO_REPO is empty" && exit 1)
	@if [ ! -d "$(PROTO_DIR)/.git" ]; then \
		echo "Cloning $(PROTO_REPO) into $(PROTO_DIR)"; \
		mkdir -p "$(dir $(PROTO_DIR))"; \
		git clone "$(PROTO_REPO)" "$(PROTO_DIR)"; \
	else \
		echo "Updating $(PROTO_DIR)"; \
		git -C "$(PROTO_DIR)" fetch --all --tags --prune; \
		git -C "$(PROTO_DIR)" pull --ff-only; \
	fi
	@command -v uvx >/dev/null 2>&1 || (echo "uvx not found in PATH" && exit 1)
	@mkdir -p "$(PROTO_OUT_DIR)"
	$(PROTOC) -I "$(PROTO_DIR)" --python_out="$(PROTO_OUT_DIR)" $(addprefix $(PROTO_DIR)/,$(PROTO_FILES))
	@echo "Rewriting protoc-generated absolute imports to package-relative imports"
	@find "$(PROTO_OUT_DIR)" -name '*_pb2.py' -exec sed -i.bak \
		-E 's/^import ([a-z_]+_pb2) as /from . import \1 as /; s/^from (state|util) import/from .\1 import/' \
		{} +
	@find "$(PROTO_OUT_DIR)" -name '*_pb2.py.bak' -delete

# Run example by directory name via uv.
# Usage: make run-example remote -- --flag value
run-example:
	@EXAMPLE="$(word 1,$(RUN_EXAMPLE_GOALS))"; \
	ARGS="$(wordlist 2,$(words $(RUN_EXAMPLE_GOALS)),$(RUN_EXAMPLE_GOALS))"; \
	if [ -z "$$EXAMPLE" ]; then \
		echo "Usage: make run-example <name> [args...]"; \
		echo "Example: make run-example remote -- --help"; \
		exit 1; \
	fi; \
	uv run python -m "examples.$$EXAMPLE.main" $$ARGS
