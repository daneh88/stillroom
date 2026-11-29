# Security policy

## Reporting a problem

Please don't open a public issue for a security problem. Report it privately through the repository's **Security → Report a vulnerability** page on GitHub. Include the Stillroom version, what an attacker could do, and steps to reproduce it.

You should get a reply within a week. A fix is released once it's confirmed, and you'll be credited unless you'd rather not be.

## Supported versions

Only the latest release receives security fixes.

## What's in scope

Stillroom handles private photos and the face data derived from them, so these areas matter most:

- **Phone import.** A temporary HTTP server on the local network, protected by a pairing code (`engine/phone_transfer.py`).
- **The local media protocol and window security policy** (`src-tauri/src/main.rs`, `src-tauri/tauri.conf.json`).
- **File operations.** Copy import, duplicate recycling, backup and restore.
- Anything that sends library data off the PC. Stillroom is designed never to do this.
