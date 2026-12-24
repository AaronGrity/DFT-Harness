# Linux development commands. All generated artifacts stay in this checkout.
PYTHON ?= $(shell command -v python3.9 || command -v python3)
OUT ?= build/dft.pyz
CONSOLE ?= console
CARGO_TARGET_DIR ?= supervisor/target

.PHONY: check test-architecture test-smoke test-codex test test-closed-loop test-site test-rust build-cli build-console

check:
	"$(PYTHON)" -IB harness/tools/architecture.py

test-architecture: check
	cd harness && "$(PYTHON)" -EsB -m unittest discover -s tests/architecture -t . -v

.PHONY: test-expert
test-expert: check
	cd harness && "$(PYTHON)" -EsB -m unittest -v tests.runs.test_rule_summary \
		tests.flow.test_claims tests.flow.test_signal_rules tests.debug.test_drc_review \
		tests.debug.test_recheck tests.flow.test_review_input tests.flow.test_mapping \
		tests.flow.test_production_review tests.flow.test_windows tests.debug.test_wave_review tests.architecture.test_prompt_scope \
		tests.flow.test_prepare tests.flow.test_discovery tests.debug.test_investigation_review \
		tests.advice.test_rule_evaluation tests.architecture.test_flow_host tests.architecture.test_flow_assist

# No site examples, archives, EDA tools, GUI, network or prebuilt supervisor.
test-smoke: test-architecture test-expert
	cd harness && "$(PYTHON)" -EsB -m unittest -v tests.flow.test_flow_spec \
		tests.debug.test_debug tests.console.test_light_facts tests.console.test_light_prompt \
		tests.advice.test_knowledge_server

# Optional real-client acceptance test. Uses a disposable home, never a model turn.
test-codex:
	cd harness && "$(PYTHON)" -EsB -m unittest -v tests.architecture.codex_client

# Optional local integration. Provide a wave environment, Icarus Verilog and vcd2fst.
.PHONY: test-wave-review
test-wave-review: check
	"$(PYTHON)" -IB harness/integrations/wave-mcp/test_review.py -v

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
