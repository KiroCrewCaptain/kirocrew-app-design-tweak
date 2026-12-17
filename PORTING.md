# Porting notes: built-in → external app

This repository was ported from Kiro Crew's built-in app at
`src/kiro_crew/apps/builtins/design_tweak/` (KiroCrew `main` at `4bb268b4e9`),
its dashboard page at `website/src/apps/design-tweak/`, its store art at
`website/public/app-assets/design-tweak/`, and its tests: the one under the app's
own `tests/` that tests the app (`test_windows_support.py`), the nine
`test/test_design_tweak_*.py` files with their shared
`test/design_tweak_backend_helpers.py`, and the ten website tests named in
[Tests](#tests). Every change Kiro Crew made to that wheel copy since, up to
`main` at `b2582547d9`, is ported here too: see
[Wheel fixes ported since the snapshot](#wheel-fixes-ported-since-the-snapshot).

Line numbers below refer to that commit unless they name a file in this
repository. "Gap" means something the built-in gets from Kiro Crew that an
external app has no public way to get today. Each gap is a Kiro Crew change, not
a change here.

## What carried over unchanged

- `app.json` `name` (`design-tweak`), `version` (`0.10.0` at the port, `0.10.1`
  with the wheel fixes below, `0.10.2` once it reaches only public host surfaces), `author`, `tags`, `skills`, `defaultEnabled`
  (`false`), `platform`, `permissions.storage`, every display field, `useCases`
  and `configuration`. `tests/test_manifest_contract.py` compares them with the
  built-in's manifest (`tests/fixtures/builtin-app.json`), the version as never
  below the built-in's: a first adoption pin's version equals the wheel copy's,
  so the Kiro Crew change that pins this release sets the wheel copy to `0.10.1`
  with it.
- The backend's process model: a stdlib `ThreadingHTTPServer` the gateway spawns
  and reverse-proxies at `/apps/design-tweak/api/*`, with `port: "auto"` and
  `healthCheck: "/health"`. Every route, its validation and response shape, the
  project registry, the request queue, the static preview servers, the injecting
  dev-server proxy, dev-server discovery and lifecycle, the credential and
  crew-home fences, and the log-tail redaction are the built-in's five modules
  line for line: `diff` against them shows only the host bridge, the `/health`
  field and the three changes in the table below.
- The data location and format. The gateway hands a spawned backend
  `KIROCREW_APP_DATA_DIR = <data home>/apps/design-tweak/data`, which
  `backend/server.py` already read first (built-in `server.py:151-157`), so a
  user's `config.json` (registered projects), `queue/` and `handled/` are read as
  they are.
- The agent's progress tool: the `agentTools` block in `app.json` (the tool
  `design_tweak_update_thread`, its description, argument schema, title and
  answer cap, on the route `agent-tools`) is the built-in's, byte for byte, and
  `backend/http_api.py` serves `POST /api/agent-tools` as the same one `/thread`
  write the built-in's backend does (`tests/test_agent_tools.py`).
- `inject/select-to-edit.js` (the in-preview overlay) and
  `skills/visual-edit/SKILL.md`, byte for byte. The skill's name, and so its
  materialized name, is the built-in's.
- The page's markup, class strings and behaviour, its saved-state keys
  (`ste_dims_map`, `ste_rail_w`, `ste_disconnected`), and the per-project chat
  slot key (`design-tweak-<digest of the folder path>`), so an existing user's
  sessions, layout and pins come back.

## What changed, and why

| Built-in | Here | Why |
|---|---|---|
| `"entryPoint": "kiro_crew.apps.builtins.design_tweak.backend.server"` (`app.json:38`) | `"entryPoint": "backend/server.py"` | A module-style entry resolves only inside the Kiro Crew package (`apps/backend.py:450-460`, `shipped_builtin_module_path`). A file entry inside the app's own tree is the external form. |
| A spawned backend | Still a spawned backend, **not** `backend.hooks` | Deliberate. This backend starts the user's own dev server, binds its own loopback preview servers and relays their WebSockets: in-gateway hooks would run all of that inside the gateway process. The launcher wraps an app backend in the OS sandbox and the cgroup ceiling at spawn (`apps/backend.py`), and keeping the process also keeps the proxy path, so `/apps/design-tweak/api/agent-tools` (the agent's progress route, gap 3) and the page's backend paths are the built-in's. The App Kit hook-context seams (`ctx.require_owner`, `ctx.embed`, `ctx.sdk_level`, and level 2's `ctx.lifecycle`, `ctx.turns`, `ctx.untrusted` and `ctx.auto_approve`) have no consumer in a spawned backend, and none of them is something the built-in used. |
| `from kiro_crew.apps.builtins.design_tweak.backend import dev_preview, http_api, preview_files, request_state` (`backend/server.py:33-38`) | Relative imports, with a script-form fallback (`backend/server.py:33-45`) | The gateway runs a file entry as a script (`python backend/server.py`, working directory the app root), where there is no package; the tests import it as the `backend` package. The fallback adds the script's own directory to `sys.path`, so an isolated launch (`python -I`) finds the siblings too (`tests/test_spawned_script.py`). |
| `from kiro_crew... import ...` at module top (`backend/server.py:39-65`, `backend/preview_files.py:14-15`, `backend/request_state.py:23`) | One feature-detected host bridge, `backend/_host.py`, over public surfaces only | See [Host bridge](#host-bridge-public-kiro-crew-surfaces-only). |
| `sel().log_api_access(..., source="builtin-app")` (`backend/http_api.py:90`) | `source="app"` | This copy is an installed app and says so, with the source the host's own app audit SDK writes. |
| `/health` | Adds `hostGaps: []` | Names any host capability this process could not import, so an operator can see why something is refused. |
| `handle = log.open("wb")` passed to the dev server and never closed (`backend/server.py:856`) | Opened in a `with` block around the spawn (`backend/server.py`, `_start_dev_proc`) | The child gets its own copy of the descriptor; the built-in kept one open file per dev server for the backend's lifetime. Found by this repository's tests, which run with warnings as errors. |
| `iconUrl` / `heroImage*` / `screenshots` as absolute `/app-assets/...` files (`app.json:5`, `:55-61`) | `iconPath` / `heroImage*` / `screenshots` as repo-relative PNGs under `assets/` | A registry app's art is repo-relative, and the catalog's publish step refuses SVG for a non-builtin source. The PNGs were rendered from the built-in SVGs (the icon at 512×512 on an opaque tile with its `--ico-a` / `--ico-b` tokens resolved to fixed pink and violet; heroes at 1200×675 and detail banners at 1200×288, with transparent corners). The original SVGs are kept beside them. The store screenshot is the README's light hero. |
| `ui.pages` `[{"route": "/design-tweak", "icon": "Paintbrush"}]`, page compiled into the dashboard (`app.json:31`, `website/src/apps/builtinRegistry.ts:79`) | `ui.entry: "dist/index.mjs"` (a committed ESM bundle built from `ui/src/`), `ui.pages` `[{"route": "/apps/design-tweak", "label": "Design Tweak"}]`, no `icon` | An installed app ships its page as a bundle AppHost loads. The legacy `/design-tweak` route, nav id and `Paintbrush` glyph of an ADOPTED record come from Kiro Crew's adoption pin (`legacyNav`), never from this manifest, so a fresh install cannot claim them. |
| `permissions.api` `["/apps/design-tweak/api", "/apps/design-tweak/api/*"]` (`app.json:22-25`) | The same two, plus `"=/api/chat"` and `"/api/chat/slots"` | The page sends the batch and creates, binds, resumes and reads its per-project chat slot on the host's chat endpoints: `POST /api/chat?ws=1`, `POST /api/chat/slots`, `POST /api/chat/slots/{key}/project`, `POST /api/chat/slots/{key}/resume` and `GET /api/chat/slots/{key}` (`ui/src/api.ts`). The compiled built-in page called them as dashboard code; a bundle calls through the scoped client, which refuses an undeclared path. `=/api/chat` names the send's one path exactly (App Kit seam level 7), and `/api/chat/slots` is a prefix because a slot's key is a path segment. kirodotdev/KiroCrew#36342 declares the same two entries in the built-in's own manifest, so they are no widening (gap 2). |
| App Store copy keys in the dashboard catalogs (`website/src/components/appstore/appManifest.ts:199-205`) | `l10n` block in `app.json`, one entry per shipped non-English locale | The listing copy travels with the app. It is the `manifest` subtree of `ui/i18n/<locale>.json`, kept equal by a test. The built-in has no `highlights`, so neither does the block. |
| `"license": "MIT"` (`app.json:8`) | `"license": "Apache-2.0"` | The built-in's code shipped under Kiro Crew's Apache-2.0 licence, which is this repository's `LICENSE`; the manifest now says the same. Adoption does not compare it. |
| `"minKiroCrewVersion": "0.1.0"` (`app.json:17`) | `"0.12.0"` | The first Kiro Crew whose dashboard reads `l10n` and whose adoption can carry this record. The page uses only names every earlier App SDK exports. |

## Host bridge: public Kiro Crew surfaces only

The backend runs under the gateway's own interpreter (it has no
`requirements.txt`, so no app venv is made), so it calls the host's own security
code instead of copying it, which would drift from the policy every other Kiro
Crew surface enforces. Since 0.10.2 every such call goes through one of two
public surfaces: the App Kit proxy signature check and the public backend SDK
(`kiro_crew.apps.backend_sdk`, App Kit level 7 and later). No private
`kiro_crew` name is reached. Each import is feature-detected (`try` /
`except Exception`), each SDK name is read only when the gateway's `SDK_LEVEL`
is at least the level that published it, and a missing one never widens access.
`tests/test_no_host_imports.py` pins the two imports and every SDK name with its
level (and, against the real host, that each is public at that level);
`tests/test_host_stand_ins.py` checks every stand-in refuses; the CI job
`real-host` runs the whole backend suite against the real Kiro Crew at
`b2582547d9` (which also reads `app.json`'s `agentTools` through the host's own
manifest reader and schema builder), and the `test` job against
`tests/host_double.py`. The highest level read is 18, so the adoption pin's
`minAppSdkLevel` is 18.

| Host name | Level | Use | Without it |
|---|---|---|---|
| `kiro_crew.apps.proxy_auth.verify_proxy_request` | (App Kit) | The gateway's signature on every proxied request | Every route but `/health` answers 401 (App Kit `api-reference.md`, "Proxy Authentication") |
| `backend_sdk.is_sensitive_path`, `contains_sensitive_path` | 7 | The shared credential fence, on every project root and served file | Every path is sensitive: no project registers and nothing is served |
| `backend_sdk.DENIED_ROOT_PARTS` | 17 | The credential dot-dirs the static server also refuses inside a project | The set at the commit this was ported from (the fence itself still refuses everything) |
| `backend_sdk.read_bytes_nofollow`, `FileTooLargeError` | 7 | The link-safe, inode-pinned read behind the static preview and `package.json` | Every read is refused |
| `backend_sdk.scrub_outbound` | 7 | The redaction pass on comment and thread text, both ways, and on a failed dev server's log tail, through the active (companion-aware) policy | The text is withheld, never shown unredacted |
| `backend_sdk.iter_credential_matches` | 17 | The static server's refusal to serve a text file carrying a key | Every text file reads as carrying one: nothing textual is served |
| `backend_sdk.audit_log` | 7 | The security event log, attributed to the app the gateway named | The audit line goes to this process's own log |
| `backend_sdk.nvm_version_bin_dirs` | 18 | The nvm install layout, to find `npm` / `pnpm` / `yarn` | Only the fixed install directories are searched |
| `backend_sdk.trusted_system_bin` | 18 | The trusted `lsof`, `netstat`, `taskkill` and `osascript` | No system tool is run: no listener is listed, no foreign server is adopted, and a stop ends the spawned child alone |
| `backend_sdk.address_covers_loopback` | 18 | Whether a listener answers `127.0.0.1` | No listener is adopted |
| `backend_sdk.is_link_or_junction` | 7 | Link checks in the static server's folder scan | The same check, stated locally |

What used to come from the host's private platform helpers is now this app's own
code in `backend/_host.py`, `backend/server.py` and `backend/dev_preview.py`,
none of it a security decision of the host's (`tests/test_own_helpers.py`):

- `IS_POSIX`, `IS_MACOS`, `SIGTERM`, `SIGKILL`, `CREATE_NEW_PROCESS_GROUP`,
  `UTF8_TEXT` and the `\\?\` prefix fold: standard-library values.
- `replace_file`: the rename that publishes `config.json` and a request file,
  retried on Windows for about two seconds while a reader holds the destination
  (what the host's `replace_with_retry` did since Kiro Crew #29267).
- The listener table for the ports the dev server's own log names
  (`server._tcp_listeners`): the trusted `lsof -iTCP:<port> -sTCP:LISTEN` on
  POSIX and the trusted `netstat -ano` on Windows (locale-independent LISTEN
  detection, both address families). It only nominates a holder:
  `dev_preview.owned_listener` adopts one only when its pid is the spawned dev
  server or inside its tree.
- `get_ppid`: the parent pid (`/proc` on Linux, a Toolhelp snapshot on Windows,
  "no parent known" elsewhere) for the Windows walk that proves a listener is
  inside the spawned dev server's tree, bounded by `PROC_TREE_MAX_DEPTH` and
  ended at the spawned pid. POSIX proves it through the child's own process
  group instead.
- `kill_own_tree`: the stop of the dev server this backend spawned. It takes the
  `Popen`, never a pid from a listener table, a log or a request. On POSIX it
  signals the child's own process group (started with `start_new_session`) only
  while the child is unreaped, so no other process can hold that id; a group
  that is not the child's own, or this process's group, is never signalled. On
  Windows it runs the trusted `taskkill /T /F` on the child's pid only while the
  child is running (this process's handle keeps the pid from being reused), and
  without a trusted `taskkill` ends the child alone through that handle.

## Remaining gaps

None of these blocks the adoption pin any more: gap 2 is closed by
kirodotdev/KiroCrew#36342 and gap 3 by kirodotdev/KiroCrew#33141, and gap 1 blocks
deleting the wheel copy, not pinning this one (owner ruling on Kiro Crew #26967).
Each open one needs a Kiro Crew change or an owner decision, not a change here.

1. **A public backend seam for spawned app processes (closed in 0.10.2).** Every
   host name now comes from Kiro Crew's public backend SDK (App Kit seam level 7,
   `kiro_crew.apps.backend_sdk`) or the App Kit proxy check, and the process
   helpers the SDK does not offer (a listener table, a parent pid, a process-tree
   stop) are this app's own, scoped to the dev server it spawned: see
   [Host bridge](#host-bridge-public-kiro-crew-surfaces-only). Nothing reached
   blocks deleting the wheel copy any more. Every name resolves on Kiro Crew
   `main` (the `real-host` job; `/health` answers `hostGaps: []`).
2. **The chat grant (closed by kirodotdev/KiroCrew#36342).** Adoption's permission-parity
   check (E9, `apps/builtin_adoption_checks.py`, `permission_refusal`) holds back
   every entry the built-in's approved set does not hold, and a built-in approves
   what its wheel copy ships at every start. kirodotdev/KiroCrew#36342, under the owner
   ruling on Kiro Crew #26967 (an app gets what its built-in already uses,
   declared in the wheel copy first), declares `"=/api/chat"` and
   `"/api/chat/slots"` in the wheel copy, so the release that ships it grants both
   to every existing user before the pin, and this `app.json` declares the same
   list. Kiro Crew's `test/test_design_tweak_permission_parity.py` registers the
   real wheel copy and asks `permission_refusal` of that list (`None`) and of the
   list plus one more host path (`permission_widening`). The built-in page reached
   these routes as compiled dashboard code with no declaration; this bundle calls
   them through the scoped client, which refuses an undeclared path, so neither
   entry can be dropped without breaking delivery to the agent.
   `=/api/chat` is an exact entry: it covers the send and no child, so the rest of
   `/api/chat/*` (folders, channel targets, headroom, mode) stays out of reach.
   `/api/chat/slots` is a prefix, which the slot routes need because their key is
   a path segment; on the per-slot routes an app caller reaches only the slots it
   owns (`dashboard/slot_ownership.py`), and the slot list
   (`GET /api/chat/slots`) shows an app token only its own slots. The exact entry
   is App Kit seam level 7: a host below it reads `=/api/chat` as a literal no
   path equals, so the send fails closed there, and the pin's `minAppSdkLevel` is
   at least that (see [Release handoff](#release-handoff-one-commit-for-both-pins)).
   `tests/test_manifest_contract.py` and `ui/tests/hostBoundary.test.ts` pin the
   list, every page call it covers, and the chat routes it does not. A fresh
   install shows both entries on the trust prompt.
3. **The agent's progress tool after adoption (closed by kirodotdev/KiroCrew#33141).**
   The tool no longer lives in Kiro Crew: this app declares it (`agentTools`) and
   serves it (`POST /api/agent-tools`), exactly as the wheel copy does since Kiro
   Crew #32660, and the core lists and forwards it through the app-agnostic
   `apps/app_agent_tools.py` seam. That seam read the block only for a
   builtin-owned record, so an adopted user's agent would have lost
   `design_tweak_update_thread` and the comment dots would never turn done.
   kirodotdev/KiroCrew#33141 also lists the block of a record adopted from its pin
   (`_adopted_first_party_apps`, through `adopted_under_pin_trust`: the wheel pins
   the app, the record is adopted from the pin's repository, and the execution
   grant is bound to that repository), keeping a tool only when its name,
   description, title, `inputSchema`, `maxResultChars` and the block's `route`
   equal the wheel copy's. This `app.json` carries the wheel copy's block
   unchanged (`tests/test_agent_tools.py`, `tests/test_manifest_contract.py`).
   A copy installed from a clone, not moved by adoption, is not first-party, so
   its agent is still not handed the tool; that is the App Kit rule for every
   installed app (`app-kit-platform.md` section 30.1). Core's
   `data/mcp_tool_titles.json` row for the tool leaves with the wheel copy; the
   chat then labels the call from the tool's own name.
4. **Execution trust.** Closed by adoption: a built-in's spawned backend is
   admitted without a grant (`apps/backend.py`, `is_builtin_app`), and adoption
   writes the grant for this repository in the same transaction that moves the
   record (E6, `plan_grant`). A fresh install goes through the normal trust
   dialog, as every installed app does.
5. **Chat send transport.** The receipt contract of the dashboard's
   `chat-core/transport/sendTurn.ts` (deadline, refusal, unconfirmed) is restated
   in `ui/src/sendTurn.ts`, over a wire through the scoped client
   (`ui/src/api.ts`, `chatSendWire`). The SDK exports no send helper for an app
   that posts into a session of its own. Carried locally; it does not block the
   pin.
6. **Dashboard primitives.** `components/ui/dropdown-menu` (Radix), the
   `FolderBody` collapsible, `components/RadioChipGroup`, `hooks/usePointerDrag`,
   `utils/timeAgo` and `i18n/format`'s `fmtList` are not in the UI SDK:
   `ui/src/DropdownMenu.tsx` is a small local menu with the same call shape, items
   and keyboard handling; `ui/src/FolderBody.tsx`, `ui/src/RadioChipGroup.tsx` and
   `ui/src/usePointerDrag.ts` are copies; `ui/src/timeAgo.ts` rebuilds the helper
   on the SDK's `fmtRelative`, and `ui/src/fmtList.ts` rebuilds `fmtList` on the
   SDK's `activeLocale`. Carried locally; it does not block the pin.
7. **Styles (closed by kirodotdev/KiroCrew#41900).** The page keeps the
   built-in's Tailwind utility class strings. Kiro Crew's adopted-app class
   safelist (`website/src/tailwind-adopted-app-classes.css`) lists every utility
   this tree's `ui/src/` uses at each pinned commit, so the dashboard's
   stylesheet keeps them once the compiled built-in page is gone.
8. **Core still names this app.** Kiro Crew #28355 made core independent of the
   app's code: `test/test_core_design_tweak_decoupling.py` pins that no core
   module or script imports it, and that the only core strings naming it are the
   `security_posture.py` rows for its three backend modules. What else still
   names it leaves with the built-in: `data/mcp_tool_titles.json` (gap 3),
   `docs/apps.md`, `website/src/apps/builtinRegistry.ts`,
   `website/src/components/appstore/appManifest.ts`, `website/eslint.config.js`,
   the capture and light-card scripts under `website/scripts/`, the
   `apps.designTweak.*` keys in the dashboard catalogs, the sample installed app
   in `tests_fixtures/rich/apps/design-tweak/`, and the core tests that list its
   spawns and paths (`test/spawn_audit_app_spawns.py`, `test/test_spawn_audit.py`,
   `test/test_builtin_app_platform_declarations.py`,
   `test/test_builtin_backend_address_reuse.py`, `test/test_nvm_xdg_call_sites.py`,
   `test/test_pem_scan_callers_linear.py`,
   `test/test_windows_extended_prefix_containment.py`,
   `test/test_windows_replace_retry_sweep.py`,
   `test/test_denied_root_parts_shared.py`). They go, or are re-pointed at a
   neutral fixture, in the Kiro Crew change that pins 0.10.2 and removes the
   built-in.
9. **Not in the catalog.** `KiroCrewApps/catalog/official-registry.json` has no
   `design-tweak` row; one (`type: git`, this URL, the pinned commit) is needed
   before the built-in can be removed.
10. **Store listing localization.** The catalog's publish step does not carry
    `l10n` yet, so a store row that is not installed shows the English fields. An
    installed copy is localized from its own manifest.
11. **Sidebar icon on a fresh install.** The Lucide `Paintbrush` glyph and the
    `/design-tweak` route are shown only for an adopted record (from Kiro Crew's
    pin). A fresh install from the App Store lives at `/apps/design-tweak` with
    the `iconPath` image.

## Wheel fixes ported since the snapshot

Every Kiro Crew commit that changed the wheel copy (the built-in's package, its
dashboard page or its tests) between `4bb268b4e9` and `b2582547d9`:

| Kiro Crew | What changed there | Here |
|---|---|---|
| #28355 `5632b47b50` | Core made independent of the app; the website tests moved beside the page; the agent tool's data moved into the app | The test moves need nothing here. `designTweakBoundary.test.ts` tests the dashboard's own import boundary and has no counterpart (`ui/tests/hostBoundary.test.ts` is this repository's); its new `api.typedErrors.test.ts` is `ui/tests/api.typedErrors.test.ts`, without the case for the dashboard's tunnel-edge 429 relabel, which `ui/src/appApi.ts` does not carry |
| #28602 `2b6d7b726f` | A wrong-typed `config.json` field or draft `comments` reads as its default | `backend/request_state.py`; `tests/test_config_coercion.py` |
| #29267 `bcd9def964` | The state-file rename retries on Windows | `backend/request_state.py`, through `_host.replace_file` since 0.10.2 (this app's own bounded retry) |
| #29673 `bf07772aad` | The project-path and dev-server URL fields carry an accessible name | `ui/src/DesignTweakPage.tsx`, two strings in every `ui/i18n/` catalog; `ui/tests/DesignTweakInputNames.a11y.test.ts` |
| #31871 `a47c2d4eff` | History and Dimensions expose `aria-expanded` | `ui/src/DesignTweakPage.tsx`; the History and Preview UI tests |
| #31445 `7aaf1b10d7` | The static server's credential scan uses the public `iter_credential_matches`; an unused import goes | `backend/_host.py`, `backend/preview_files.py`, `backend/server.py` |
| #32774 `273fa43631` | Preview / Edit is a named radio group | `ui/src/DesignTweakPage.tsx`, `ui/src/RadioChipGroup.tsx` (gap 6), one string per catalog; the Overlay and Preview UI tests |
| #32829 `db353b73d5` | The rail splitter drags by touch and pen (Pointer Events) | `ui/src/useDesignTweakPageState.ts`, `ui/src/usePointerDrag.ts` (gap 6); the Project rail UI test |
| #28541 `906be01163` | A static preview's `<base href>` and the no-entry page's links URL-quote folder names | `backend/preview_files.py`; `tests/test_backend.py` |
| #32660 `17024148f6` | The agent tool is declared in `app.json` (`agentTools`) and served at `POST /api/agent-tools` | `app.json`, `backend/http_api.py`, `tests/fixtures/builtin-app.json`; `tests/test_agent_tools.py` (gap 3) |
| #33111 `d86392c545`, #33160 `02d4cbe1c4` | A request chip's status counts are joined with the locale's own narrow list, not an English comma (Chinese and Japanese read "、") | `ui/src/DesignTweakPage.tsx`, `ui/src/fmtList.ts` (the dashboard's `fmtList`, which the SDK does not export: gap 6); the Requests UI test |
| #28650 `a6965dedc1` | Changing or clearing a project's preview URL, or re-adding its folder with a new one, stops the live proxy still fronting the old dev server, so the next preview binds the new URL | `backend/http_api.py`; `tests/test_backend_dev_proxy.py` |
| #28538 `f8a3e1149a` | A static preview's source file is URL-decoded the way the static server decodes the path it serves; encoded traversal is still refused | `backend/request_state.py`; `tests/test_backend_queue.py` |
| #34592 `026b96cb39` | A request id that ends in a newline is refused (`\Z`, not `$`), and the upstream header-name pattern is anchored the same way | `backend/request_state.py`, `backend/server.py`; `tests/test_queue_routes.py`, `tests/test_backend_dev_proxy.py` |
| #34934 `73e4637261` | A folder URL's `sourceFile` names the entry HTML the static server serves for it | `backend/request_state.py`; `tests/test_backend_queue.py` |
| #31863 `b0233ea0a6`, #36950 `1bef13ee6d` | The redaction tests use synthetic credentials (the host no longer treats AWS's documented example key as one), and a weak test asserts a real outcome | `tests/test_backend_queue.py`, `tests/test_devproc.py`, `tests/synthetic_credentials.py` (Kiro Crew's `testing.synthetic_credentials` values, rebuilt for the host-free run) |
| #36342 `0efa908818` | The wheel copy declares `=/api/chat` and `/api/chat/slots` | `app.json`, `tests/fixtures/builtin-app.json` (gap 2) |
| #37408 `028c39db49` | The host masks only a credential's value, a URL keeping its shape; the redaction tests say so | `tests/test_backend_queue.py`, `tests/host_double.py` (0.10.2) |
| #40370 `c309b97c64` | The dev-server tests replace `Popen` on the backend's own `subprocess` binding, not the global one the host's resolver pool also spawns through | `tests/test_devproc.py` (0.10.2) |
| #40914 `5673a8177d` | The Node lookup skips the drive-less `/...` directories on Windows | `backend/dev_preview.py`, `tests/test_windows_support.py` (this repository's #5) |
| #44437 `52b9779dd1` | The preview listeners answer only a loopback `Host` | `backend/dev_preview.py`, `backend/preview_files.py`, `backend/server.py`, `tests/test_preview_host_guard.py` (this repository's #6) |
| This repository's #22, for kirodotdev/KiroCrew#15976 | Delete request asks in-app instead of through `window.confirm`, and the delete action moves into `useDesignTweakPageState`. The request is taken when the question opens, and a Delete press on another request while it is open is ignored. Deleting a different request while one is in flight still works. Cancel and Escape return focus to the row's menu trigger, because choosing a menu item now focuses the trigger, as Radix does | `ui/src/ConfirmDialog.tsx` (new, the dashboard's `useConfirm` over the SDK's `Modal` and `Btn`, as the Meetings app restates it), `ui/src/useDesignTweakPageState.ts`, `ui/src/DesignTweakPage.tsx`, `ui/src/DropdownMenu.tsx` (an item focuses the trigger), `common.cancel` in every `ui/i18n/` catalog, `Btn` and `Modal` in `ui/src/kirocrew-sdk.d.ts` and the test stub; `ui/tests/DesignTweakHistoryCov80.test.tsx`, `ui/tests/confirmAction.ts` (new) |

## UI

The page is `ui/src/`, ported from `website/src/apps/design-tweak/` with the same
markup, class strings and behaviour. `npm run build` in `ui/` writes the
committed `ui/dist/index.mjs`; CI rebuilds it and fails on a difference. Every
SDK name the bundle imports exists on a host before App Kit level 1, so it needs
no namespace feature checks (`tests/test_manifest_contract.py` reads the built
file).

| Built-in | Here |
|---|---|
| Plain same-origin `fetch` to this app's routes and the host chat endpoints (`api.ts:32`, `:37`, `:227`) | The host's scoped client, `useAppApi().raw`, bound once at the page root (`ui/src/appApi.ts`); a path outside `permissions.api` is refused in the browser |
| `api/apiError.toApiError` | `ui/src/appApi.ts` `ApiError`, with the server's own sentence |
| `chat-core/transport/sendTurn` (`api.ts:14`, `useDesignTweakPageState.ts:16`) | `ui/src/sendTurn.ts` (gap 5) |
| `react-router-dom` `useNavigate` (`useDesignTweakPageState.ts:14`) | SDK `useNavigate` (the one "open in chat" hop) |
| `components/Clickable`, `components/ErrorNotice`, `hooks/useImeGuard` | The same from `@kirocrew/app-sdk/ui` and `@kirocrew/app-sdk` |
| `components/ui/dropdown-menu`, `components/FolderBody`, `utils/timeAgo`, `i18n/format` `fmtList` | `ui/src/DropdownMenu.tsx`, `ui/src/FolderBody.tsx`, `ui/src/timeAgo.ts`, `ui/src/fmtList.ts` (gap 6) |
| `i18n/t.i18nT` with `apps.designTweak.*` keys | `t()` in `ui/src/i18n.ts` over `ui/i18n/<locale>.json` (all 12 dashboard locales): the subtree (English from `en.json` plus `en.manual.json`), plus `pages.chatPage.send_failed`, `pages.chatPage.send_failed_with_error`, `api.client.accepted_body_unreadable`, `pages.chat.recoveryCard.no_response_returned` and `components.confirmDialog.cancel` as `common.*`. Exact locale, then base language, then English |

## Tests

| Built-in test | Here | Change |
|---|---|---|
| `test/test_design_tweak_backend.py`, `_backend_dev_proxy.py`, `_backend_queue.py`, `_devproc.py`, `_discovery.py`, `_project_routes.py`, `_queue_routes.py`, `_relay_paths.py`, `test/design_tweak_backend_helpers.py` | `tests/test_backend.py`, `test_backend_dev_proxy.py`, `test_backend_queue.py`, `test_devproc.py`, `test_discovery.py`, `test_project_routes.py`, `test_queue_routes.py`, `test_relay_paths.py`, `tests/design_tweak_backend_helpers.py` | Import `backend`. `requires_symlinks` and `wait_until` come from `tests/helpers.py` (the same contracts as Kiro Crew's). The tests that start a real loopback server now also close it (`server_close()`), since this suite runs with warnings as errors. |
| `apps/builtins/design_tweak/tests/test_windows_support.py` | `tests/test_windows_support.py` | The host's `PortListener` and `address_covers_loopback` come from `tests/host_double.py` (the real ones in the `real-host` job). |
| `apps/builtins/design_tweak/tests/test_agent_api_tool.py` | `tests/test_agent_tools.py` | The declaration (equal to the built-in's; validated by the host's own reader and schema builder in the `real-host` job) and the backend route, plus the whole path onto a stored thread. The gateway-admission and proxy-header cases test Kiro Crew's own forwarding route and stay with it (`test/test_app_agent_tools.py`). |
| `test/test_design_tweak_config_coercion.py` | `tests/test_config_coercion.py` | Import `backend`. |
| (none) | `tests/test_no_host_imports.py`, `tests/test_host_stand_ins.py`, `tests/test_own_helpers.py`, `tests/test_spawned_script.py`, `tests/test_manifest_contract.py` | The pinned, guarded host imports and backend SDK names; every stand-in refuses and `/health` names the gaps; the app's own listener tables, parent pid, retried rename and own-tree stop; the backend started the way the gateway starts it (and with `-I -S`); the manifest's parity with the built-in, the bundle's imports, an adoptable tree. |
| `website/src/test/DesignTweakApiCov80.test.ts`, `designTweakDelivery.test.ts`, `DesignTweakHistoryCov80.test.tsx`, `DesignTweakOverlayBridgeCov80.test.tsx`, `DesignTweakPreviewCov80.test.tsx`, `DesignTweakProjectRailCov80.test.tsx`, `DesignTweakRequestsCov80.test.tsx`, `designTweakSlotContract.test.ts`, `designTweakStaysInApp.test.ts`, `website/src/apps/design-tweak/DesignTweakPage.owners.test.tsx` | `ui/tests/`, the same names and cases | Run by vitest on jsdom with SDK stand-ins (`ui/tests/stubs/`) and a `PointerEvent` polyfill (`ui/tests/setup.ts`; the dashboard's suite runs on happy-dom). The navigation case mocks the SDK's `useNavigate` instead of the router's. The `api.get` / `api.post` cases use a path inside `permissions.api`. Test-only type annotations were added where the stricter `tsc` here asked. |
| (none) | `ui/tests/i18n.test.ts`, `ui/tests/hostBoundary.test.ts` | Catalog coverage, placeholders and fallback; the declared grant, the scoped client's refusal, and the send wire's receipt reading. |

## Verified against a real gateway

Before publishing, this tree, installed from a clean clone, was run in an
isolated Kiro Crew gateway at the App Kit level-1 commit (`99161724c0`) with only
the built-in copy removed (a gateway that ships the built-in refuses a second
install under the same name): installed, trusted and enabled through the
dashboard API. The gateway spawned `backend/server.py` inside its sandbox with
`hostGaps: []`; the page loaded at `/apps/design-tweak`; a folder registered
through `POST /projects` previewed from the static loopback server; Edit mode
and a right-click opened the overlay's comment box; a sent request reached the
project's own chat session; and a live agent, once its session was trusted in
the chat, edited the project's CSS and posted its progress and "done" notes
through `design_tweak_update_thread` onto each comment's thread, after
which the page marked the comments done and reloaded the preview. That run
predates Kiro Crew #32660: the tool was then core's own, posting to
`/apps/design-tweak/api/thread`. On a Kiro Crew with #32660 that path is gone
and the declared tool is not listed for this copy (gap 3). The README
media (`docs/media/media.json`) are from that setup.

## What Kiro Crew keeps doing

The release that adds adoption still ships the built-in. A user's built-in
record moves onto this repository at the commit Kiro Crew pins, on the restart
after the tree is fetched and verified; a record that cannot move (offline, a
refused grant, or the operator's admission policy) keeps running the
built-in copy, unchanged. The KiroCrewApps catalog gets a `git` row for this
repository at that same commit in the same release. The Kiro Crew change that
pins 0.10.2, with gaps 1 and 7 closed, also removes the built-in (gap 8); from
then on a record that never adopted adopts at the next restart after STAGE
fetches the pin, and the pin row carries the deleted copy's grants and
`agentTools` block, so the host lists the progress tool as before.

## Release handoff: one commit for both pins

The adoption pin and the catalog row must name the same commit, and that commit
must be the ported tree, and the pinning Kiro Crew change sets the wheel copy's
`version` to this tree's (`0.10.1`) in the same commit (adoption refuses any
other with `version_mismatch`). The pin needs kirodotdev/KiroCrew#36342 (without it
E9 refuses the chat entries) and kirodotdev/KiroCrew#33141 (without it an adopted
user's agent loses its progress tool), both on Kiro Crew `main`. Set
`minAppSdkLevel` to 8 with `--min-sdk-level 8`: level 2 is the host that reads
`agentTools`, and the exact `=/api/chat` entry is documented as level 7, but it
landed after the level-7 constant did, so a level-7 host cut before it (Kiro Crew
0.13.0) reads `=/api/chat` as a literal no path equals and the page could not
send. Level 8 is the first that always carries it. From 0.10.2 the pin is computed
with `--min-sdk-level 18`, the highest backend SDK level the tree reads.

1. Call this repository's `main` head, a full 40-hex SHA, `C`
   (`git rev-parse HEAD`).
2. In the Kiro Crew release PR that adds adoption, run
   `python3 scripts/adoption_pin.py compute <this URL> C --min-sdk-level 8` and add the row it
   prints (commit, `treeSha256`, `archiveSha256`, `legacyNav`) to
   `src/kiro_crew/apps/adoption-pins.json`; then
   `python3 scripts/adoption_pin.py verify`. Until that row exists the release
   adopts nothing, and the catalog row must not be added.
3. Add the KiroCrewApps row for `design-tweak`: `"type": "git"`, this URL,
   `"ref": "C"`. Never a branch name or a placeholder.
4. Check that both files name the same `C`, and that GitHub serves it: in a
   fresh clone, `git fetch origin C` succeeds and `git cat-file -t C` prints
   `commit`.
5. The catalog PR stays a draft, labelled hold-for-release, until the Kiro Crew
   release that ships adoption is published.
