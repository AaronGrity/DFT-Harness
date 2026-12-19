# Linux development commands. All generated artifacts stay in this checkout.
PYTHON ?= $(shell command -v python3.9 || command -v python3)
OUT ?= build/dft.pyz
CONSOLE ?= console
CARGO_TARGET_DIR ?= supervisor/target

.PHONY: check test-architecture test-smoke test test-closed-loop test-site test-rust build-cli build-console

check:
	"$(PYTHON)" -IB harness/tools/architecture.py

test-architecture: check
	cd harness && "$(PYTHON)" -EsB -m unittest discover -s tests/architecture -t . -v

# No site examples, archives, EDA tools, GUI, network or prebuilt supervisor.
test-smoke: test-architecture
	cd harness && "$(PYTHON)" -EsB -m unittest -v tests.flow.test_flow_spec \
		tests.debug.test_debug tests.console.test_light_facts tests.console.test_light_prompt

# Exercise the offline planning-to-Debug-Case lifecycle. This does not invoke EDA.
test-closed-loop: check
	cd harness && "$(PYTHON)" -EsB -m unittest -v tests.debug.test_debug_case tests.debug.test_debug_session tests.advice.test_debug_case_advice

# Protect ordinary regression runs from inherited site settings.
test:
	cd harness && env -u DFT_TEST_SITE "$(PYTHON)" -EsB -m unittest discover -v

# Only plan the explicitly selected local project. No execution or export.
test-site:
	@case "$$DFT_TEST_SITE" in /*) test -d "$$DFT_TEST_SITE" ;; *) false ;; esac || \
		{ echo "DFT_TEST_SITE must be an existing absolute directory" >&2; exit 2; }
	"$(PYTHON)" -EsB harness/agent.py plan -p "$$DFT_TEST_SITE/dft.project.json" > /dev/null

test-rust:
	cargo test --offline --locked --manifest-path supervisor/Cargo.toml --target-dir "$(CARGO_TARGET_DIR)"

build-cli: check
	"$(PYTHON)" -IB harness/build.py --cli-only --out "$(OUT)"

build-console: check
	cargo build --offline --locked --release --manifest-path supervisor/Cargo.toml --target-dir "$(CARGO_TARGET_DIR)"
	"$(PYTHON)" -IB harness/build.py --cli-only --engine "$(CARGO_TARGET_DIR)/release/dft-supervisor" --out "$(CONSOLE)"
	(cd "$(CONSOLE)" && sha256sum -c SHA256SUMS && DFT_PYTHON="$(PYTHON)" ./dft doctor)
