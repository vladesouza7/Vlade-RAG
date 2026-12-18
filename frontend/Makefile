# DocMind. Python with uv; CSS with the Tailwind standalone CLI (no Node.js in the build).
TAILWIND_VERSION := 4.3.5
TAILWIND := .bin/tailwindcss
LUCIDE_VERSION := 1.94.0
LUCIDE := .bin/lucide-static
CSS_OUT := src/docmind/static/css/app.css

UNAME_S := $(shell uname -s)
UNAME_M := $(shell uname -m)
ifeq ($(UNAME_S),Darwin)
  TW_OS := macos
else
  TW_OS := linux
endif
ifneq ($(filter arm64 aarch64,$(UNAME_M)),)
  TW_ARCH := arm64
else
  TW_ARCH := x64
endif

.PHONY: help css css-watch icons dev test test-py test-js lint format check

help:
	@echo "make css        build $(CSS_OUT) (downloads the Tailwind CLI $(TAILWIND_VERSION) to .bin/)"
	@echo "make icons      rebuild the Lucide icon font with the icons in use (lucide-static $(LUCIDE_VERSION) in .bin/)"
	@echo "make css-watch  rebuild the CSS when a template, script or tailwind/*.css changes"
	@echo "make dev        DocMind on http://127.0.0.1:8090 with reload"
	@echo "make test       Python and JavaScript tests"
	@echo "make lint       ruff check and format check"

$(TAILWIND):
	mkdir -p .bin
	curl -fsSL -o $@ https://github.com/tailwindlabs/tailwindcss/releases/download/v$(TAILWIND_VERSION)/tailwindcss-$(TW_OS)-$(TW_ARCH)
	chmod +x $@

css: $(TAILWIND)
	$(TAILWIND) -i tailwind/input.css -o $(CSS_OUT) --minify

css-watch: $(TAILWIND)
	$(TAILWIND) -i tailwind/input.css -o $(CSS_OUT) --watch

# The npm tarball of lucide-static, read with tar: no Node.js needed.
$(LUCIDE)/package.json:
	mkdir -p $(LUCIDE)
	curl -fsSL https://registry.npmjs.org/lucide-static/-/lucide-static-$(LUCIDE_VERSION).tgz | tar xz -C $(LUCIDE) --strip-components=1

# Run after adding or changing an icon (class li-<name>), then commit static/vendor/lucide/.
icons: $(LUCIDE)/package.json
	grep -q '"version": "$(LUCIDE_VERSION)"' $(LUCIDE)/package.json
	uv run python scripts/build_icons.py $(LUCIDE)

dev:
	uv run uvicorn docmind.app:dev_app --factory --reload --host 127.0.0.1 --port 8090

test: test-py test-js

test-py:
	uv run pytest -q

test-js:
	node --test tests/js/*.test.mjs

lint:
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts

format:
	uv run ruff format src tests scripts
	uv run ruff check --fix src tests scripts

# The committed CSS must match the sources (CI).
check: css
	git diff --exit-code -- $(CSS_OUT)
