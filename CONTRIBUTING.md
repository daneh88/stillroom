# Contributing to Stillroom

Thanks for helping. Stillroom is a local photo library for Windows. Photos, faces and places stay on the user's PC, and every change has to keep that true.

## Before you start

- For a bug, open an issue with the Stillroom version (Settings → About), your Windows version and the steps that reproduce it. Leave out personal photos, and don't attach real faces or library files.
- For a new feature, open an issue first so we can agree that it fits. Stillroom deliberately has no cloud, account or telemetry.
- Report security problems privately, as described in [SECURITY.md](SECURITY.md).

## Set up and build

You need Windows x64, the MSVC C++ build tools and Windows SDK, Rust stable for `x86_64-pc-windows-msvc`, Node.js 22.12 or newer, Python 3.11 x64 and Microsoft Edge WebView2. Run these from the repository root in PowerShell:

```powershell
.\scripts\build-windows.ps1 -EngineOnly
npm ci
npm run tauri -- dev
```

`.\scripts\build-windows.ps1` without arguments builds the full installer. [docs/PROJECT.md](docs/PROJECT.md) explains the architecture, and [docs/API.md](docs/API.md) describes the protocol between the window and the Python worker.

## Checks to run before a pull request

```powershell
.\.build\venv\Scripts\python.exe -m pytest -q tests
npm run check
npm test
npm run format:check
.\.build\venv\Scripts\python.exe -m black --check engine tests scripts
cargo fmt --check --manifest-path src-tauri\Cargo.toml
```

Install `pytest==9.2.0` and `black==25.1.0` into `.build\venv` first if they're missing. Prettier 3.6.2, Black 25.1.0 and rustfmt format the code.

The desktop scripts in `scripts\smoke-*.cjs` drive the built app against a disposable library. Run them for changes to import, the timeline, people or media.

## Guidelines

- Keep changes small and focused, and add a test for new behaviour. Most tests should be fast unit tests in `tests/` or `src/*.test.ts`.
- A new worker method needs an entry in `Catalogue._build_routes` and one in `METHODS` in `src-tauri/src/main.rs`. `tests/test_dispatch.py` checks that the two lists match.
- The catalogue format is a contract with existing libraries. Read the schema-version section of [docs/API.md](docs/API.md) before changing tables.
- Use only synthetic or properly licensed images in test fixtures and screenshots.
- Update the user guide (`README.md`) when visible behaviour changes.

## Licence

Stillroom is licensed under the GNU GPL, version 3 or later. By contributing, you agree that your contribution is licensed under the same terms. See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md).
