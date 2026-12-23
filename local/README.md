# Running fhir-web locally (this fork)

fhir-web built from this fork, a local Keycloak for login, the OpenSRP FHIR Gateway in front of the
FHIR server, and the OpenSRP HAPI server that `OpenSrp2-cdith/cdith-additions` already runs on port 8085.
Goes with branch `keycloak-login` of CDiTH/OpenSrp2 (the OpenSRP app with login turned on).

## First-time setup on a new machine

1. **Secrets:** `cp local/.env.example local/.env && chmod 600 local/.env`, then fill in every value
   (any long random string, e.g. `openssl rand -hex 24`). Never commit `.env`.
2. **FHIR server:** in CDiTH/OpenSrp2 on branch `keycloak-login`, start HAPI from `cdith-additions`
   and run `scripts/seed_server.sh` (forms, maps, care plans, and the Composition `app` that the
   app and the gateway need).
3. **Keycloak, gateway, fhir-web** (from `local/`):
   ```sh
   python3 -I make_realm.py            # writes keycloak/realm-fhir.json (git-ignored)
   docker compose up -d --build        # first build takes a while
   python3 -I make_realm.py --apply    # roles, groups, test users hw1/hw2 (passwords from .env)
   python3 -I make_test_tree.py        # India > Test District > Test PHC > Village A/B, Team A/B
   ```
4. **Phone app:** in `android/local.properties` of OpenSrp2 (git-ignored) set
   `SKIP_AUTHENTICATION=false`, `OAUTH_BASE_URL=http://10.0.2.2:8180/auth/realms/fhir/`,
   `OAUTH_CLIENT_ID=fhir-core-android`, `FHIR_BASE_URL=http://10.0.2.2:8090/fhir/` (the gateway),
   build the debug app and log in as `hw1`.

| What | Where | Login |
|---|---|---|
| fhir-web | http://localhost:3100 | `webadmin` / `FHIR_WEB_ADMIN_PASSWORD` in `local/.env` |
| Keycloak admin console | http://localhost:8180/auth/admin | `KEYCLOAK_ADMIN` / `KEYCLOAK_ADMIN_PASSWORD` in `local/.env` |
| FHIR Gateway (via nginx) | http://localhost:8090/fhir, `/LocationHierarchy`, `/PractitionerDetail` | Bearer token from Keycloak |
| FHIR server (HAPI) | http://localhost:8085/fhir | none (started from cdith-additions; the app reaches it through the gateway) |

## Start / stop

```sh
# 1. The FHIR server first (from the OpenSRP repo)
cd ~/Projects-2/OpenSrp2-cdith/cdith-additions && docker compose up -d

# 2. fhir-web + Keycloak + gateway
cd ~/Projects-2/fhir-web/local
python3 -I make_realm.py            # writes keycloak/realm-fhir.json (imported on Keycloak's first start)
docker compose up -d --build        # first build takes a while
python3 -I make_realm.py --apply    # after editing make_realm.py: add missing roles to the running Keycloak
docker compose down                 # stop (keeps Keycloak's data)
```

`local/.env` holds the generated passwords and secrets. It is git-ignored and readable only by you.
Print the fhir-web password with: `grep FHIR_WEB_ADMIN_PASSWORD local/.env`

## How the pieces talk

```
browser ──▶ fhir-web :3100 (React + Express login server)
   │            │ token exchange (server side, keycloak:8080)
   │ login page ▼
   ├──────▶ Keycloak :8180, realm "fhir"  ◀── Keycloak admin API (User management pages)
   └──────▶ gateway-proxy :8090 (nginx: CORS)
               └─▶ gateway (OpenSRP FHIR Gateway: checks token + roles; LocationHierarchy, PractitionerDetail)
                      └─▶ HAPI :8085/fhir (host.docker.internal)

OpenSRP app (emulator) ──▶ Keycloak :8180 (login, client fhir-core-android)
                       └─▶ gateway-proxy :8090 (only its own villages' data)
```

## Keycloak realm (`make_realm.py`)

* Roles `GET_/POST_/PUT_/DELETE_<RESOURCE>` and `MANAGE_<RESOURCE>` for the resources fhir-web's access
  control knows (`packages/rbac/src/constants.ts`) plus the ones the OpenSRP app and patient pages read
  (CarePlan, MedicationRequest, ...). The gateway allows a call when the user has `MANAGE_<RESOURCE>` or
  `<METHOD>_<RESOURCE>`.
* `WEB_CLIENT`: the gateway requires exactly one of `WEB_CLIENT` / `ANDROID_CLIENT`. Web users are not
  filtered by care team or location; that sync filtering is for phone users.
* User attribute `fhir_core_app_id` (`app`, the OpenSRP app id here) and a token mapper on client
  `fhir-web` that copies it into tokens: the gateway refuses tokens without it.
* Group `fhir-admin` (every `MANAGE_` role + `WEB_CLIENT`) and user `webadmin` (that group + Keycloak
  `realm-admin`). Client `fhir-web` (confidential; secret from `.env`).
* Phone users: role `ANDROID_CLIENT` (the gateway sends them only their own locations' records),
  public client `fhir-core-android` (password login, token lifespan 1 hour so a phone whose clock is
  a little behind does not send expired tokens), group `health-worker` (read app setup, manage
  patient data; it needs `MANAGE_ORGANIZATION` because school registration creates Organizations).
* Login session: realm "SSO Session Idle" and "SSO Session Max" are both 10 hours. With Keycloak's
  default idle of 30 minutes the refresh token died before the phone's 1-hour access token, so the
  app could never renew and every login ended after about an hour ("Token is not active", back to
  the login screen). Idle must stay longer than the access token. fhir-web sessions get 10 hours too.
* `make_test_tree.py`: test locations, teams (Organizations), care teams and the links between them
  (Team A ↔ Village A ↔ hw1, Team B ↔ Village B ↔ hw2).
* `keycloak/realm-fhir.json` is imported only when Keycloak starts with an empty database;
  `make_realm.py --apply` adds anything missing to the running one and never deletes.

## FHIR Gateway (`gateway` + `gateway-proxy`)

* Image `onaio/fhir-gateway-plugin:v3.2.0` (repo onaio/fhir-gateway-extension: Google's FHIR Info
  Gateway + OpenSRP's permission checker and custom endpoints). Native ARM build.
* `TOKEN_ISSUER=http://keycloak:8080/...` + `RUN_MODE=DEV`: tokens name `localhost:8180` as issuer, which
  the container cannot reach; DEV mode lets the issuer name differ (signatures are still checked).
* `gateway-proxy` (nginx, `gateway-proxy/default.conf`) answers the browser's CORS checks. The gateway's
  custom endpoints only allow the request headers `authorization, cache-control`, but fhir-web always
  sends `Content-Type`, so Chrome blocked the Location pages. A real deployment's nginx / ingress plays
  this part. It also forwards host and port so paging links point at `localhost:8090`.
* Location tree: root Location `india` ("India", administrative level 0), set as
  `REACT_APP_FHIR_ROOT_LOCATION_ID`. The gateway drops locations without a `type` coding
  `https://smartregister.org/codes/administrative-level` (levels 0-10) from `LocationHierarchy`;
  fhir-web gives each new location its parent's level + 1.

## Changes to the fork

* Care teams (`packages/fhir-care-team`, `CreateEditCareTeam/utils.tsx`): saving an edited care team
  no longer adds its members twice, and keeps the managing organization when it was not changed.
  Tests updated plus two new ones.
* `REACT_APP_COMMODITIES_LIST_RESOURCE_ID: commodities` (docker-compose.yml): without it Commodity
  Management only shows "List id is either incorrectly configured or missing". fhir-web creates
  `List/commodities` when the first commodity is added.
* Sidebar logo: the config template sets `REACT_APP_MAIN_LOGO_SRC` / `_COLLAPSED_LOGO_SRC` to "", so the
  sidebar showed a broken image ("The logo"). docker-compose.yml mounts the app's own OpenSRP logos
  (`app/src/assets/images`) into the served folder and points both settings at them.
* Gateway cache: `opensrp_cache_timeout_seconds: "0"`. By default the gateway keeps LocationHierarchy
  for 300 s, so a location just added in fhir-web stayed missing from the Hierarchy tree for up to
  5 minutes. Off is fine on one local machine; keep the default on a shared server.
  (HAPI also reuses a repeated search's result for 60 s; that is switched off in the OpenSRP repo's
  `cdith-additions/docker-compose.yml`.)
* Location Hierarchy tree (`packages/fhir-location-management`):
  * `LocationTree/index.tsx`: closing a place now also closes the places open inside it. Before, an
    open child re-opened its parent straight away (the tree has `autoExpandParent` on), so the arrow
    seemed dead. The path to the selected place is opened only when a different place is selected,
    not again every time the tree reloads (that undid the user's closing after each save).
  * `LocationUnitList/index.tsx`: after the tree reloads (e.g. after a save), the selected place is
    looked up again in the new tree, so the table on the right shows a just-added child without
    selecting the place again.
  * Tests: all 50 in the package pass when run one at a time (`jest --runInBand`). In a parallel run,
    `detailsTabs` or `AddEditLocationUnit/eusm` can time out now and then, on the original code too.
* Group Management's "Edit" link does nothing: it is an unfinished placeholder in upstream fhir-web
  (`fhir-group-management/.../GroupList/index.tsx`), left as is; the page is view-only.
* Menu items turned off (docker-compose.yml; set back to "true" and restart fhir-web to show them):
  * `REACT_APP_ENABLE_FHIR_HEALTHCARE_SERVICES: "false"`: Healthcare Services is empty and the phone
    app does not use it.
  * `REACT_APP_ENABLE_FHIR_GROUP: "false"`: Group Management is view-only and not needed now. This only
    hides the page: households, school classes, the one-person group per health worker and products
    (Commodity Management, which has its own setting) are still Groups and keep working.
* `Dockerfile`: the React build stage runs on the build machine's own CPU (`--platform=$BUILDPLATFORM`).
  The output is static files, and the final image stays `linux/amd64` (its base image is Intel-only),
  so on Apple Silicon only the small final stage runs under emulation.

## Workarounds (in `local/docker/`, used via `command:` in docker-compose.yml)

* The image's start script runs confd 0.16.0 (an Intel Go binary) to write `config.js`; it crashes
  under Rosetta with `rosetta error: bss_size overflow`. `start.sh` does the same steps, with
  `render-config.js` (Node) writing `config.js` from the same template.
* `REACT_APP_OPENSRP_SENTRY_CONFIG_JSON: "{}"` in docker-compose.yml: the template's default for the
  Sentry setting is an empty string, and the app runs `JSON.parse` on it at load
  (`app/src/configs/env.ts`), so without Sentry the page stays blank
  (`SyntaxError: Unexpected end of JSON input`). This one is not Mac-specific.
* Logout: `REACT_APP_OPENSRP_LOGOUT_URL: ""`. Unset, the template falls back to Ona's staging OpenSRP v1
  server; fhir-web calls it (with the user's token) before the Keycloak logout, the call fails, and it
  stops with "There was a problem logging out". `EXPRESS_OPENSRP_LOGOUT_URL` stays unset (the docs'
  `"null"` makes the server fetch the address "null") and `EXPRESS_SERVER_LOGOUT_URL` points at 3100.
* The template lacks `REACT_APP_ENABLE_USERS`, `_USER_GROUPS`, `_USER_ROLES` and `_USER_SYNC`, so those
  menus would fall back to the build-time defaults in `app/.env.sample` (off). `render-config.js` also
  passes through every `REACT_APP_*` variable the template does not list.
