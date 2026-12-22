# Browser smoke tests

From the checkout, run `python3 tests/browser/run.py` with Docker Compose 2.24.4 or later.
The first run downloads Chromium and builds the app and database. The runner creates
a fresh Compose project with its own internal network, generated credentials and volumes.
It signs in through the API, opens each top-level page, checks for browser errors and
follows one synthetic Mac application through **Devices → Applications → Catalog**.
It also adds a passkey on My Account with Chromium's virtual authenticator and signs in
with it alone, at `http://localhost:8001`: a browser offers passkeys only to a secure
context, which over plain HTTP is localhost, so the runner shares the app container's
network namespace. It checks that `http://looninspect.test:8001`, where the other tests
run, and `http://127.0.0.1:8001` offer no passkey and say why.
The command prints the Playwright results and removes the project when it finishes.

The **Docker image** CI job runs the same suite with `--ci-images`. It tests the
`looninspect:ci` and `looninspect-db:ci` images built earlier in that job with its cached Chromium runner.
