# Meshy + Tripo Studio remote MCP integration

## What is connected
- Meshy remote MCP: `https://mcp.meshy.ai/mcp`.
- Tripo **Studio** MCP: `https://msapi.tripo3d.ai/mcp` (not the developer CLI/API).
- Standard Streamable HTTP + OAuth authorization code/PKCE using the official Python MCP client. Provider-owned browser consent and local loopback redirect. No API key, password, cookie extraction or payment API.

## Configure on the user's Windows machine
Pull the repository and update the Python environment:

```powershell
git pull
python -m pip install -e .
python -m stack3d.remote_cli login meshy
python -m stack3d.remote_cli login tripo
```

Sign in to each provider in the browser and allow the requested permissions. Do not send passwords, OAuth codes, or tokens in chat or paste them into config files. Login lists the available remote tools on success.

```powershell
python -m stack3d.remote_cli tools meshy
python -m stack3d.remote_cli tools tripo
python -m stack3d.remote_cli account meshy
python -m stack3d.remote_cli account tripo
```

The Meshy account command calls its read-only plan/balance tools. Tripo's published tool list does not expose a documented credit-balance endpoint; confirm Free account and available credits in Studio Membership/Usage History. If the live tool list shows a new balance tool, do not invoke it until verified and added to the read allowlist. Meshy's documentation currently conflicts about whether Free remote MCP is usable. Treat OAuth/tool discovery on the actual Free account as the decisive test. If rejected, report blocked, never upgrade.

## Workflow
1. Create/approve the existing asset brief.
2. Discover provider schemas via `remote_provider_tools`. Check plan and balance via read-only calls. Use current tool schemas, not guessed parameter names. Select the eligible provider based on brief and remaining verified free credits.
3. Stage exact arguments with `stage_remote_operation`. This does not call the remote tool, spend credits or upload anything.
4. The local operator approves the exact tool, arguments and quote (Free account/no billing and sufficient credits). The client's MCP interface intentionally cannot grant its own credit approvals.

   ```powershell
   python -m stack3d.remote_cli approve OPERATION_ID
   ```

   Review official pricing for those arguments; enter the actual maximum credits and live free balance, including any paid-credit exclusions. If price or available free balance is uncertain, decline. Approval lasts 15 minutes; the argument hash is bound to the exact operation. Only one outstanding approval per provider is allowed; submitted operations still require a fresh balance check for subsequent tasks. This is intentionally a manual safety gate for remote actions until live pricing/balance schemas can be automatically verified, a limitation relative to the fully autonomous goal. Do not set an arbitrary estimate to force execution.
5. Call `execute_remote_operation` once. For an asynchronous provider task, obtain the real provider task ID using `remote_operation_result`; poll via the appropriate allowlisted read tool. If the call outcome is uncertain, inspect task history and reconcile locally using `python -m stack3d.remote_cli reconcile OPERATION_ID`, then begin a new operation only if required. Never blindly retry. No subscription/purchase/top-up tools exposed.
6. Obtain the actual GLB link via an asset/task/export response (`remote_asset_read` records it privately). `remote_artifact_links` shows indexes and hosts without exposing signed links. `download_remote_version` downloads a GLB from that response and passes it through the native Blender pipeline. The download permits HTTPS only, provider hosts by default, rejects redirects/nonpublic addresses/non-GLB and files over 256 MiB. Some signed CDN/S3 hosts may need a specifically verified exact hostname in the local `download-hosts.json` (see below); alternatively download to the asset workspace's imports directory and call `import_remote_version`. Never download arbitrary user-supplied URLs through the integration. Record the actual origin/license; free-plan rights and export allowances are provider-specific.
7. Complete the existing visual review and iteration process. Each charged or allowance-consuming operation requires a fresh verified quote. The current ranking of local generators remains unchanged; selecting between connected remote providers is client-driven until real plan/price metadata are benchmarked.

## Privacy and credential storage
The repository contains only source/docs/tests and public endpoints. All OAuth tokens, client registration, exact remote operation args/results (potentially containing private asset URLs), credit approvals and reconciliation are stored **outside the repository**, under:
- Windows: `%LOCALAPPDATA%\3d-asset-orchestrator\`
- Linux/macOS: `~/.local/share/3d-asset-orchestrator/`

POSIX directories/files use 0700/0600. On Windows the user's profile ACL applies. The SDK's tokens are in local JSON (not encrypted by the app); protect your OS account. The OAuth callback never logs codes, and the CLI/server never stores account passwords. Workspace assets stay in ignored `workspace/` unless you deliberately choose another directory. Do not commit generated assets, tokens, signed URLs, operation state or account output. `.gitignore` provides defense in depth; source commits should still use an explicit file allowlist.

For a verified external CDN hostname only, the local private folder may contain:
```json
{"meshy":["your-verified-exact-cdn-host.example"],"tripo":[]}
```
Name the file `download-hosts.json`; no credentials in it. The default allows only the respective provider domain. Do not allow arbitrary hosts.

Remove local tokens with:
```powershell
python -m stack3d.remote_cli logout meshy
python -m stack3d.remote_cli logout tripo
```
Provider-side revocation, if desired, happens in your account authorization settings.

## Official documentation
- [Meshy remote MCP](https://docs.meshy.ai/en/api/remote-mcp)
- [Meshy MCP hosted page](https://www.meshy.ai/mcp)
- [Tripo Studio MCP](https://www.tripo3d.ai/product-doc/studio/mcp/mcp-guide)
- [Tripo Studio MCP credit rules](https://www.tripo3d.ai/help/mcp/how-do-credits-work-with-tripo-studio-mcp)

## Verification
Tests use synthetic tokens and mocked remote sessions, not live account data. Public unauthenticated initialization/endpoint probes returned HTTP 401 for both remote services. Authenticated tool discovery and actual generation require owner OAuth authorization on their local machine. No credits were spent during development.

## v0.3 — Meshy live quoting and optional bounded auto-run

The authenticated Free account structured response contract supports standard geometry and a live price table. The bridge now distinguishes `check_rigging` as a **charged** action. It never uses it as a balance/read-only probe. The public CLI account report and orchestrator account response omit the account email.

After updating, an operator can check live account/price/tool discovery without consuming credits:

```powershell
.\.venv\Scripts\python.exe -m stack3d.remote_cli verify-meshy
```

Optional one-time approval for a locally bounded total amount of free credits (replace the example with your desired allowance):

```powershell
.\.venv\Scripts\python.exe -m stack3d.remote_cli enable-meshy-auto 25
```

Confirm FREE if appropriate. This enables exact live pricing for supported default/known standard-geometry variants of text preview, image-to-3D, 2k refinement and check-rigging only. Unknown parameters/prices, paid plans, missing structured price data, insufficient live balance and exhausted local allowance fail closed. Every automatic operation checks the current authenticated plan and credit balance before reserving; the price is rechecked before submitting once. The reservation ledger conservatively counts reserved credits even when the outcome is uncertain. No replenishment is automatic. New login/logout disables the stored allowance. To revoke:

```powershell
.\.venv\Scripts\python.exe -m stack3d.remote_cli disable-meshy-auto
```

Other Meshy operations and Tripo continue to require explicit quote/credit approval. The policy lives in private local storage; no login/plan details or account-specific balances are committed. The automatic quote contract has synthetic tests; the user must authorize and run any real generation locally. A Free account can have geometry/texture/download restrictions; having positive credits does not guarantee every output is downloadable.
