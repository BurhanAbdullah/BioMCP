# Observed PowerMCP architecture and BioMCP mapping

**Audit target:** `Power-Agent/PowerMCP`  
**Observed branch:** `main`  
**Observed commit:** `10dbd9a8ef81bbf0e1c790ba4faca25e7f1af336`  
**BioMCP comparison baseline:** `main` at `8914fdbbbc89bd88e9b7d080edce464d1a7b7cfa`

This document records repository structures and behaviors inspected in those revisions. It distinguishes what PowerMCP actually implements from patterns that may be useful in BioMCP. It does not claim that the two projects have equivalent scientific domains or validation requirements.

## 1. PowerMCP repository layout

The recursive Git tree contained 2,494 entries, with no truncation. The repository is organized around one top-level directory per scientific application or integration, plus a shared launcher/installer package and a cross-cutting test suite.

| Area | Observed contents | Architectural role |
|---|---|---|
| `powermcp/` | Registry, CLI, runner, wizard, doctor, config, paths, sandbox, client-config writers, solver-case and result-validation helpers | Shared installation, launch, configuration, and interoperability platform |
| `pandapower/`, `PyPSA/`, `ANDES/`, `Egret/` | Engine-specific MCP server entrypoints and domain helpers | Python power-system solver integrations |
| `OpenDSS/` | Thin entrypoint, `core/` engine/server/state, and grouped `opendss_tools/` modules | Modular server for a stateful simulation engine |
| `PSSE/`, `PSLF/`, `PowerWorld/`, `PowerFactory/`, `PSCAD/` | Vendor-specific entrypoints, local software integration, and supporting files | Commercial or locally installed application bridges |
| `HOPE/`, `GenX/`, `surge/`, `LTSpice/`, `PLEXOSDB/` | Application-specific servers, adapters, and helper modules | Specialized tool integrations |
| `tests/` and server-local test directories | Shared platform tests, engine tests, fixtures, evidence | Contract, regression, and integration validation |
| `.github/workflows/` | Test and PyPI publish workflows | CI and release automation |

The `PSSE/psspy_command_json/` directory contains a large set of command reference JSON files (the tree includes more than two thousand entries under `PSSE/`). These are domain command metadata, not separate MCP servers.

## 2. Server-per-integration pattern: observed variants

PowerMCP has a distinct integration identity for each tool in `powermcp/registry.py`. Most integrations expose one MCP server entrypoint, but the implementation is not literally one Python file per server in every case.

### 2.1 Direct, single-file servers

Examples inspected:

- `pandapower/panda_mcp.py`
- `PyPSA/pypsa_mcp.py`
- `ANDES/andes_mcp.py`
- `Egret/egret_mcp.py`
- `PSSE/psse_mcp.py`
- `PSLF/pslf_mcp.py`
- `PowerWorld/powerworld_mcp.py`
- `PowerFactory/MCP_PowerFactory.py`
- `LTSpice/ltspice_mcp.py`
- `surge/surge_mcp.py`

These files create an MCP server using the MCP Python SDK's `MCPServer` (imported under the local alias `FastMCP` in many files), register tools with `@mcp.tool()`, and expose a stdio entrypoint. The server code calls the underlying scientific package or vendor API rather than reimplementing the simulator.

The servers are not identical internally: several maintain a module-level loaded-case/session state, while others expose stateless operations or analysis over file paths.

### 2.2 Modular server factories

Two concrete modular patterns were inspected:

- OpenDSS: `OpenDSS/opendss_mcp.py` imports `create_mcp()` from `OpenDSS/core/server.py`. The factory registers tool groups from configuration, model, simulation, results, and interactive-view modules. An engine-aware wrapper initializes the native engine when a tool is invoked, not when the server is constructed.
- PSCAD: `PSCAD/pscad_mcp/main.py` defines `create_server()` and registers application, project, data, and simulation-set tool groups from `pscad_mcp/tools/`.

HOPE also uses a package server and a PowerMCP-owned adapter layer. Its server imports the shared core after applying captured PowerMCP configuration.

### 2.3 Package-owned server reuse

PowerIO is a special case. The registry declares `run_kind="package"` and launches `powerio.mcp` from the installed PowerIO distribution. PowerMCP intentionally does not vendor a second copy of that server.

PLEXOSDB is another explicit reuse case: its integration builds and re-exports the upstream `plexosdb-mcp` server, then adds two R2X-based tools. The registry deliberately launches it as a script to avoid an import-name collision with the upstream package.

**Pattern to carry into BioMCP:** give each independently discoverable scientific integration its own registry identity and server entrypoint. Use a factory plus grouped modules when an integration grows. Reuse an upstream MCP server only when its ownership and lifecycle are clear; do not create wrapper copies merely to make the layout uniform.

## 3. Registry, installer, and launcher

### 3.1 Registry as the source of truth

`powermcp/registry.py` defines frozen `Tool` and `ConfigKey` records. Each tool declares:

- CLI identity and display name;
- open-source or closed-source classification;
- platform restrictions;
- optional pip extra;
- server directory and launch kind (`script`, `module`, or `package`);
- script/module entrypoint and module root;
- import probe used by diagnostics;
- captured local configuration paths;
- external solver names and explanatory notes.

The CLI, wizard, doctor, and runner consume this metadata rather than maintaining independent lists. `tests/test_registry.py` checks registry consistency, package version agreement, launch-kind invariants, configured paths, and that declared entrypoints resolve.

### 3.2 Launch and distribution

`powermcp/runner.py` preflights platform, MCP SDK, and the declared importable dependency before using `runpy` to launch the selected script, module, or package. The implementation deliberately controls `sys.path` to avoid shadowing installed scientific libraries with repository folders of the same name.

`pyproject.toml` uses Hatchling. It force-includes the top-level server directories under `powermcp/_servers/` in wheels and includes source directories in the sdist. The package-consumer CI includes an isolated wheel smoke test for PowerFactory catalogs.

**BioMCP mapping:** BioMCP already has a registry-driven model in `biomcp/registry.json` and `src/biomcp/registry.py`, CLI/doctor/runner functions, and explicit console-script entrypoints in `pyproject.toml`. It uses a conventional `src/` package layout and setuptools rather than PowerMCP's top-level-server-directory packaging. Keep BioMCP's simpler packaging unless a real adapter requires external files that cannot be shipped as package data. The useful transferable invariant is that the registry, entrypoints, install metadata, and tests must agree.

## 4. Cross-engine adapter and shared-data pattern

The most important cross-engine pattern is PowerIO.

The root README documents PowerIO IR as the common exchange document. Its own server parses, emits, summarizes, diagnoses, normalizes, lowers, and computes matrices. The pandapower, PyPSA, Egret, and ANDES integrations accept the same serialized IR and convert the selected typed network state into their native solver representation. The README explicitly assigns parsing and IR semantics to PowerIO and the final simulator import to the consumer adapter.

The inspected `tests/test_powerio_server.py` exercises this with a real MATPOWER case9 fixture: PowerIO parses and serializes it; PyPSA imports it and produces a NetCDF network; pandapower imports it and produces a network with the expected bus count. It also checks direct-vs-IR matrix results, source-format fidelity, strict input validation, and overwrite behavior.

**BioMCP mapping:** BioIO is the corresponding shared scientific interoperability layer, not a copy of PowerIO's electrical model. Keep artifact identity, metadata, and execution provenance in BioIO; let domain adapters own their format-specific parsers and scientific operations. Shared contracts should not erase modality-specific semantics. A server should consume and produce explicit artifacts/provenance rather than importing another server's private implementation.

## 5. Lazy initialization and configuration

PowerMCP explicitly avoids initializing expensive or unavailable engines at import time in several integrations:

- PSS/E imports `psspy` and calls `psseinit()` on first use, after resolving configured vendor paths and bus size.
- PSLF resolves and imports its vendor module lazily.
- OpenDSS creates its engine on first tool invocation and caches only a successfully initialized engine.
- GenX resolves the external GenX.jl checkout and cluster settings at call time so the server can start without them configured.
- The runner and doctor probe pip-provided dependencies without importing the vendor engine itself.

The registry describes the paths that the installer should collect. The wizard preselects configured tools, supports dry-run, and writes client entries with an absolute Python interpreter path. The JSON client writers namespace managed entries with `powermcp_`, preserve unrelated entries, back up existing files, and use an atomic replacement. Codex uses TOML-aware editing to preserve comments and formatting.

**BioMCP mapping:** preserve lazy optional-dependency imports and the current registry-driven CLI. For new BioMCP adapters, server construction should remain possible when the optional scientific package or external executable is absent; the tool call or doctor should return a precise missing-dependency/configuration error. Do not make a factory perform expensive scientific initialization.

## 6. Path and subprocess controls

The shared PowerMCP `powermcp/sandbox.py` re-exports PowerIO's standard-library path policy rather than maintaining a second implementation. It exposes checked paths, read-tree checks, allowed-root discovery, and staged file/directory writes. PSS/E also has an audited JSON metadata file that identifies path-valued command parameters and a prohibited-command set for APIs that load or execute programs, native libraries, callbacks, or command files.

Other inspected examples:

- Image/solver file arguments are passed through checked-path helpers in pandapower and PyPSA.
- OpenDSS and other servers use staged writes for generated files.
- GenX validates job names before inserting them into generated SLURM scripts and tests the resulting shell syntax.
- ImageJ is not a PowerMCP adapter; BioMCP's ImageJ bridge uses argument-list subprocess execution, a reduced child environment, and a timeout.

These controls are distributed across the shared sandbox and server-specific boundaries; this audit does not claim every tool path is covered by one universal policy.

**BioMCP mapping:** BioMCP already bounds broker timeouts/results, restricts child environment overrides, validates MCP tool schemas, and has HTTP Host/Origin and concurrency controls. However, the inspected BioImage path helper checks file existence and byte size but does not use a common allowed-root policy; ImageJ resolves paths and runs a subprocess with a timeout and filtered environment but does not currently share a common path sandbox. Extend one reusable path/resource policy to every file-consuming adapter before adding more tools. Keep subprocess calls as argument arrays with `shell=False`; do not expose generic shell or Python execution.

## 7. Testing: unit, live-library, and vendor integration evidence

PowerMCP uses several layers rather than treating server import as proof of a working integration.

| Evidence layer | Observed PowerMCP example | What it proves |
|---|---|---|
| Registry and launcher contract | `tests/test_registry.py`, `tests/test_runner.py` | Declared launch metadata resolves; runner launches through the package entrypoint |
| Real open-source scientific package | `tests/test_operating_point.py`, `tests/test_pandapower_contingency.py` | pandapower cases are actually solved and results are checked |
| Shared-format/adapter integration | `tests/test_powerio_server.py` | Real case9 data passes through PowerIO and into PyPSA/pandapower |
| Optional package integration | `tests/test_andes_server.py` | Kundur two-area system is run through ANDES for power flow, time-domain, and eigenvalue tools when ANDES is installed |
| Commercial engine fake tests | `tests/test_psse_server.py` | Plain-Python PSS/E behavior and error handling can be tested without the licensed engine |
| Commercial engine live tests | `PSSE/tests/test_session_regression.py`, `PSSE/tests/test_dynamic_output.py` | Actual PSS/E session behavior is exercised only when a local licensed installation and data are supplied |
| Engine startup regression | `tests/test_opendss_startup.py` | Lazy initialization, failure handling, and concurrency are tested with controlled fakes |
| File/model integration | `tests/test_opendss_case_files.py` | Shipped OpenDSS references resolve with exact case on case-sensitive filesystems |
| Workflow safety | `tests/test_genx_server.py` | Generated SLURM scripts, configuration, and injection resistance are tested without claiming GenX/cluster execution |
| Vendor API surface | `PowerFactory/tests/test_state_inspection.py` | PowerFactory object/state behavior is unit-tested with explicit fake API objects |

The ANDES test module states that its optional package is skipped in the base CI job and run separately when installed. PSS/E live tests similarly skip with an explicit reason when the commercial engine or case is unavailable. PowerFactory's inspected state tests use fake API objects; separate evidence files in that directory record environment-specific function tests. A fake-object test is not the same as a live simulator test.

The shared `tests/test_powerio_server.py` is a particularly strong example: it exercises actual PowerIO, pandapower, and PyPSA APIs with a checked-in case9 fixture and asserts semantic output (bus counts, matrix dimensions/data, and emitted file round-trips), not just successful imports.

**BioMCP mapping:** BioMCP already has live MCP tool discovery, stdio invocation, a real local Streamable HTTP server/client test, BioImage file fixtures, and wheel/sdist consumer tests. Its scientific integration tests should follow the layered model: (1) pure validation tests; (2) real optional-library tests using pinned/licensed fixtures; (3) executable integration tests when the external binary is present; (4) installed-package MCP tests. Optional integrations must be marked unavailable/skipped with a reason, not called validated solely because their factory starts.

## 8. CI and release workflow

The inspected `.github/workflows/test.yml`:

- runs on pushes to `main` and pull requests;
- tests Python 3.11, 3.12, 3.13, and 3.14 on Ubuntu;
- installs the package with `[pscad,surge]` and pytest, then runs shared tests plus PowerFactory, HOPE, PSCAD, PLEXOSDB, and Surge tests;
- has a separate wheel build/install smoke test for PowerFactory catalogs.

Because the workflow does not install every optional integration extra or commercial engine, optional-engine tests can be skipped. This is not evidence that all listed servers have been live-tested in CI.

The inspected `.github/workflows/publish.yml` uses PyPI Trusted Publishing (OIDC) on a published GitHub Release or a manual retry of an existing tag. It checks that the tag points to the checked-out commit, matches the project version, and is an existing published non-prerelease release before building and publishing wheel/sdist artifacts.

**BioMCP mapping:** BioMCP's current CI at the comparison baseline runs Python 3.10–3.12 on Ubuntu, unit tests, CLI checks, live BioImage registry validation, server-factory smoke tests, registry/source/package consistency checks, a wheel and sdist installed-consumer workflow, and a website consistency job. It does not yet match PowerMCP's Python 3.13/3.14 coverage or multi-OS matrix. It already has stronger explicit package-consumer and registry/live-tool checks than a simple import-only CI. Any future matrix expansion must be backed by dependency compatibility and exact-head results.

## 9. Practical BioMCP implementation rules derived from this audit

1. **One integration identity, one server boundary.** Keep one registry entry and one installable server entrypoint per independent scientific integration. Split large tool collections into domain modules behind a single server factory.
2. **Registry is authoritative.** The declared command, optional extra, dependencies, lifecycle status, transports, and tools must match the live server and built distribution.
3. **Keep scientific engines responsible for science.** BioMCP should validate and route inputs, enforce resource boundaries, capture provenance, and transport results; it should not silently reimplement a scientific package's algorithms.
4. **Use BioIO as the shared artifact contract.** Preserve checksums, metadata, and provenance across server boundaries. Keep modality-specific data models in the adapter that owns them.
5. **Make startup independent of optional software.** Probe dependencies without executing them; defer engine initialization and return actionable errors when the tool is called.
6. **Test real behavior at each feasible layer.** Use real libraries and small checked-in fixtures where redistributable; gate licensed/external software tests with explicit skip reasons and record the tested version.
7. **Share security primitives.** Centralize path roots, symlink handling, file-size/decoded-size/record limits, subprocess policy, environment filtering, timeouts, and output caps; test the policy and its use by every adapter.
8. **Treat CI and lifecycle status as evidence.** A factory smoke test proves construction only. A live MCP contract proves tool discovery only. Scientific validation requires tests against the actual library/engine and reference outputs.
9. **Do not copy PowerMCP-specific packaging blindly.** BioMCP already uses a `src/` layout and setuptools console scripts; retain that unless an adapter needs package data or an external server layout.
10. **Keep limitations visible.** Distinguish planned, implemented-but-untested, experimental, and validated capabilities; never let a README or registry overstate the evidence.

## 10. Source files inspected

PowerMCP:

- `README.md`, `pyproject.toml`
- `.github/workflows/test.yml`, `.github/workflows/publish.yml`
- `powermcp/registry.py`, `cli.py`, `runner.py`, `wizard.py`, `doctor.py`, `config.py`, `paths.py`, `sandbox.py`, `validation.py`, `validation_adapters.py`, `clients/_common.py`, `clients/claude_desktop.py`, `clients/codex.py`
- Server entrypoints/modules: pandapower, PyPSA, ANDES, Egret, OpenDSS, PSS/E, PSLF, PowerWorld, PowerFactory, PSCAD, Surge, GenX, PLEXOSDB, LTSpice, HOPE
- Tests: `test_registry.py`, `test_runner.py`, `test_powerio_server.py`, `test_operating_point.py`, `test_pandapower_contingency.py`, `test_andes_server.py`, `test_psse_server.py`, `test_opendss_startup.py`, `test_opendss_case_files.py`, `test_genx_server.py`, `PSSE/tests/test_dynamic_output.py`, `PSSE/tests/test_session_regression.py`, `PowerFactory/tests/test_state_inspection.py`, `PSCAD/tests/test_protocol.py`

BioMCP comparison baseline:

- `README.md`, `pyproject.toml`, `.github/workflows/ci.yml`
- `src/biomcp/registry.py`, `mcp_broker.py`, `mcp_client.py`, `cli.py`, `contracts.py`, `http.py`, `transport.py`, `runner.py`, `doctor.py`, `assess.py`
- `src/biomcp_servers/bioimage.py`, `imagej.py`, `llm.py`
- `tests/test_live_registry_contract.py`, `test_server_factories.py`, `test_installed_protocol.py`, `test_mcp_http_client_contract.py`

The source list above identifies the files used for this pattern comparison; it is not a claim that every line of every binary, vendored schema, or fixture file in the PowerMCP repository was manually reviewed.
