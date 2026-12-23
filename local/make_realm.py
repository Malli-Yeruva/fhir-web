"""The Keycloak realm fhir-web and the OpenSRP FHIR Gateway log in with, for local use.

  python3 -I make_realm.py           write keycloak/realm-fhir.json (imported when Keycloak starts
                                     with an empty database)
  python3 -I make_realm.py --apply   add any missing roles / group roles to the running Keycloak
                                     (localhost:8180) through its admin API; never deletes anything

Based on onaio/fhir-web-e2e-docker's realm-import.json:
  * GET_<R>, POST_<R>, PUT_<R>, DELETE_<R>, and MANAGE_<R> (= all four) for every resource below:
    the ones fhir-web's access control knows (packages/rbac/src/constants.ts) plus the ones the
    OpenSRP app and fhir-web's patient pages read. The gateway's permission checker
    (onaio/fhir-gateway-extension PermissionAccessChecker) allows a request when the user has
    MANAGE_<RESOURCE> or <METHOD>_<RESOURCE>.
  * WEB_CLIENT: the gateway requires exactly one of WEB_CLIENT / ANDROID_CLIENT. WEB_CLIENT users
    are not filtered by care team / location (that sync filtering is for the phone app).
  * Group fhir-admin: every MANAGE_ role + WEB_CLIENT. User webadmin: that group + Keycloak
    realm-admin (needed for fhir-web's User management pages).
  * Client fhir-web (confidential).

No secrets in the file: ${FHIR_WEB_CLIENT_SECRET} and ${FHIR_WEB_ADMIN_PASSWORD} are filled in by
Keycloak from its environment on import (values live in local/.env).
"""
import json
import os
import sys
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = "http://localhost:3100"
KEYCLOAK = "http://localhost:8180/auth"
REALM = "fhir"
GROUP = "fhir-admin"

# fhirResources + webClientRoles in fhir-web's packages/rbac/src/constants.ts
FHIR_WEB_RESOURCES = [
    "Patient", "Practitioner", "PractitionerRole", "Group", "Organization", "OrganizationAffiliation",
    "HealthcareService", "Location", "Observation", "QuestionnaireResponse", "CareTeam",
    "PlanDefinition", "Questionnaire", "PractitionerDetail", "List", "Binary", "Condition", "Task",
    "Immunization", "Encounter", "Flag", "DataImport",
]
# Also read by the OpenSRP app (its sync_config.json) and fhir-web's patient pages, through the gateway
MORE_RESOURCES = [
    "CarePlan", "MedicationRequest", "MedicationAdministration", "ServiceRequest", "Procedure",
    "RelatedPerson", "Composition", "StructureMap", "Library", "Measure", "MeasureReport",
]
RESOURCES = FHIR_WEB_RESOURCES + MORE_RESOURCES
VERBS = ["GET", "POST", "PUT", "DELETE"]
CLIENT_ROLE = "WEB_CLIENT"
# The gateway refuses tokens without a fhir_core_app_id claim. For WEB_CLIENT users the value is only
# read; for ANDROID_CLIENT users it names the app's Composition config. "app" = the OpenSRP app id
# here (android/quest/src/debug/assets/configs/app). Copied into tokens by APP_ID_MAPPER.
APP_ID_ATTRIBUTE = "fhir_core_app_id"
APP_ID = "app"
APP_ID_MAPPER = {
    "name": APP_ID_ATTRIBUTE,
    "protocol": "openid-connect",
    "protocolMapper": "oidc-usermodel-attribute-mapper",
    "config": {"user.attribute": APP_ID_ATTRIBUTE, "claim.name": APP_ID_ATTRIBUTE, "jsonType.label": "String",
               "access.token.claim": "true", "id.token.claim": "true", "userinfo.token.claim": "true"},
}


# ---- OpenSRP phone app login (branch keycloak-login of the OpenSrp2 repo) ----
# The app logs in with username + password (TokenAuthenticator: grant_type=password), so its client
# is public with direct access grants. ANDROID_CLIENT users are filtered by the gateway: they only get
# records tagged with their locations (sync strategy from the app's Composition "app" on HAPI).
ANDROID_CLIENT_ROLE = "ANDROID_CLIENT"
ANDROID_CLIENT_ID = "fhir-core-android"
HW_GROUP = "health-worker"
# Records the app creates and edits
HW_MANAGE = [
    "Patient", "Group", "Encounter", "Observation", "QuestionnaireResponse", "Condition", "CarePlan",
    "Task", "MedicationRequest", "MedicationAdministration", "ServiceRequest", "Procedure",
    "Immunization", "Flag", "List", "RelatedPerson", "MeasureReport", "Organization",
]
# Definitions and the user's own team set-up, read only
HW_GET = [
    "Questionnaire", "StructureMap", "PlanDefinition", "Library", "Measure", "Composition", "Binary",
    "PractitionerDetail", "Practitioner", "PractitionerRole", "Location", "CareTeam",
    "OrganizationAffiliation",
]
# Test users; passwords are in .env (HW1_PASSWORD, HW2_PASSWORD), never in this file
TEST_USERS = [
    {"username": "hw1", "firstName": "Asha", "lastName": "Test One", "password_env": "HW1_PASSWORD"},
    {"username": "hw2", "firstName": "Asha", "lastName": "Test Two", "password_env": "HW2_PASSWORD"},
]


def hw_group_roles():
    return [f"MANAGE_{r.upper()}" for r in HW_MANAGE] + [f"GET_{r.upper()}" for r in HW_GET] + [
        ANDROID_CLIENT_ROLE]


def android_client():
    return {
        "clientId": ANDROID_CLIENT_ID,
        "name": "OpenSRP app (local)",
        "enabled": True,
        "protocol": "openid-connect",
        "publicClient": True,
        "standardFlowEnabled": False,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": True,
        "serviceAccountsEnabled": False,
        "protocolMappers": [APP_ID_MAPPER],
        # 1 hour instead of the realm's 5 minutes. The app renews a token only once its own clock says
        # it has expired (TokenAuthenticator.isTokenActive, no margin); a phone clock a minute behind
        # the server then sends expired tokens and sync gets 401 until the next renewal. Fewer renewals
        # = fewer such windows.
        "attributes": dict(ANDROID_CLIENT_ATTRIBUTES),
    }


ANDROID_CLIENT_ATTRIBUTES = {"access.token.lifespan": "3600"}

# Login session length. A refresh token lives as long as "SSO Session Idle" (Keycloak default 30 min),
# and the app only renews once its 1-hour access token has expired, so with the default every phone
# login ended after about an hour ("Token is not active" -> back to the login screen). Idle must be
# longer than the access token: 10 hours = a working day, the same as the realm's 10-hour maximum.
# Also applies to fhir-web (an idle admin stays logged in up to 10 hours); fine for a local setup.
REALM_SESSION_SETTINGS = {"ssoSessionIdleTimeout": 36000, "ssoSessionMaxLifespan": 36000}


def realm_roles():
    roles = []
    for r in RESOURCES:
        name = r.upper()
        roles += [{"name": f"{v}_{name}", "description": f"{v} {r}"} for v in VERBS]
        roles.append({"name": f"MANAGE_{name}", "description": f"All actions on {r}", "composite": True,
                      "composites": {"realm": [f"{v}_{name}" for v in VERBS]}})
    roles.append({"name": CLIENT_ROLE, "description": "Web user (FHIR Gateway: no sync filtering)"})
    roles.append({"name": ANDROID_CLIENT_ROLE,
                  "description": "OpenSRP app user (FHIR Gateway: records of the user's locations only)"})
    return roles


def group_roles():
    return [f"MANAGE_{r.upper()}" for r in RESOURCES] + [CLIENT_ROLE]


def realm():
    return {
        "realm": REALM,
        "enabled": True,
        "displayName": "OpenSRP FHIR (local)",
        **REALM_SESSION_SETTINGS,
        "roles": {"realm": realm_roles()},
        "groups": [{"name": GROUP, "path": f"/{GROUP}", "realmRoles": group_roles()},
                   {"name": HW_GROUP, "path": f"/{HW_GROUP}", "realmRoles": hw_group_roles()}],
        "clients": [{
            "clientId": "fhir-web",
            "name": "fhir-web (local)",
            "enabled": True,
            "protocol": "openid-connect",
            "publicClient": False,
            "secret": "${FHIR_WEB_CLIENT_SECRET}",
            "standardFlowEnabled": True,
            "implicitFlowEnabled": False,
            "directAccessGrantsEnabled": False,
            "serviceAccountsEnabled": False,
            "redirectUris": [f"{WEB}/*"],
            "webOrigins": [WEB],
            "attributes": {"post.logout.redirect.uris": f"{WEB}/*"},
            "protocolMappers": [APP_ID_MAPPER],
        }, android_client()],
        "users": [{
            "username": "webadmin",
            "enabled": True,
            "firstName": "Web",
            "lastName": "Admin",
            "email": "webadmin@example.org",
            "emailVerified": True,
            "attributes": {APP_ID_ATTRIBUTE: [APP_ID]},
            "groups": [f"/{GROUP}"],
            "clientRoles": {"realm-management": ["realm-admin"], "account": ["manage-account"]},
            "credentials": [{"type": "password", "value": "${FHIR_WEB_ADMIN_PASSWORD}", "temporary": False}],
        }],
    }


def write_file():
    out = os.path.join(HERE, "keycloak", "realm-fhir.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    data = realm()
    with open(out, "w") as f:
        json.dump(data, f, indent=2)
    print(f"{out}: {len(data['roles']['realm'])} roles, group {GROUP}, user webadmin, client fhir-web")


def read_env():
    env = {}
    with open(os.path.join(HERE, ".env")) as f:
        for line in f:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.rstrip("\n").split("=", 1)
                env[k.strip()] = v
    return env


def call(method, path, token=None, body=None, form=None):
    url = path if path.startswith("http") else f"{KEYCLOAK}/admin/realms/{REALM}{path}"
    headers = {}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers, method=method)) as r:
        text = r.read().decode()
        return json.loads(text) if text else None


def apply():
    env = read_env()
    token = call("POST", f"{KEYCLOAK}/realms/master/protocol/openid-connect/token", form={
        "client_id": "admin-cli", "grant_type": "password",
        "username": env["KEYCLOAK_ADMIN"], "password": env["KEYCLOAK_ADMIN_PASSWORD"]})["access_token"]

    settings = call("GET", "", token)
    if any(settings.get(k) != v for k, v in REALM_SESSION_SETTINGS.items()):
        call("PUT", "", token, REALM_SESSION_SETTINGS)
        print(f"Keycloak realm {REALM}: {REALM_SESSION_SETTINGS}")

    existing = {r["name"] for r in call("GET", "/roles?max=10000&briefRepresentation=true", token)}
    wanted = realm_roles()
    created = 0
    for r in wanted:
        if r["name"] not in existing:
            call("POST", "/roles", token, {"name": r["name"], "description": r["description"]})
            created += 1
    by_name = {r["name"]: r for r in call("GET", "/roles?max=10000&briefRepresentation=true", token)}

    linked = 0
    for r in wanted:
        if not r.get("composite"):
            continue
        quoted = urllib.parse.quote(r["name"])
        have = {c["name"] for c in call("GET", f"/roles/{quoted}/composites", token)}
        missing = [by_name[n] for n in r["composites"]["realm"] if n not in have]
        if missing:
            call("POST", f"/roles/{quoted}/composites", token, missing)
            linked += len(missing)

    groups = call("GET", f"/groups?search={GROUP}&exact=true", token)
    group = next(g for g in groups if g["name"] == GROUP)
    have = {m["name"] for m in call("GET", f"/groups/{group['id']}/role-mappings/realm", token)}
    missing = [by_name[n] for n in group_roles() if n not in have]
    if missing:
        call("POST", f"/groups/{group['id']}/role-mappings/realm", token, missing)
    print(f"Keycloak realm {REALM}: {created} roles created, {linked} composite links added, "
          f"{len(missing)} roles added to group {GROUP}")

    client = call("GET", "/clients?clientId=fhir-web", token)[0]
    mappers = call("GET", f"/clients/{client['id']}/protocol-mappers/models", token)
    if not any(m["name"] == APP_ID_MAPPER["name"] for m in mappers):
        call("POST", f"/clients/{client['id']}/protocol-mappers/models", token, APP_ID_MAPPER)
        print(f"client fhir-web: added the {APP_ID_ATTRIBUTE} token mapper")

    user = call("GET", "/users?username=webadmin&exact=true", token)[0]
    attributes = user.get("attributes") or {}
    if APP_ID_ATTRIBUTE not in attributes:  # never overwrite a value set in Keycloak or fhir-web
        attributes[APP_ID_ATTRIBUTE] = [APP_ID]
        call("PUT", f"/users/{user['id']}", token, {"attributes": attributes})
        print(f"user webadmin: {APP_ID_ATTRIBUTE} = {APP_ID}")

    apply_phone_app(env, token, by_name)


def apply_phone_app(env, token, by_name):
    """The phone app's client, the health-worker group and the test users (only what is missing)."""
    found = call("GET", f"/clients?clientId={ANDROID_CLIENT_ID}", token)
    if not found:
        call("POST", "/clients", token, android_client())
        print(f"client {ANDROID_CLIENT_ID}: created")
    else:
        client = found[0]
        attributes = client.get("attributes") or {}
        if any(attributes.get(k) != v for k, v in ANDROID_CLIENT_ATTRIBUTES.items()):
            attributes.update(ANDROID_CLIENT_ATTRIBUTES)
            client["attributes"] = attributes
            call("PUT", f"/clients/{client['id']}", token, client)
            print(f"client {ANDROID_CLIENT_ID}: attributes {ANDROID_CLIENT_ATTRIBUTES}")

    groups = call("GET", f"/groups?search={HW_GROUP}&exact=true", token)
    group = next((g for g in groups if g["name"] == HW_GROUP), None)
    if group is None:
        call("POST", "/groups", token, {"name": HW_GROUP})
        group = next(g for g in call("GET", f"/groups?search={HW_GROUP}&exact=true", token)
                     if g["name"] == HW_GROUP)
        print(f"group {HW_GROUP}: created")
    have = {m["name"] for m in call("GET", f"/groups/{group['id']}/role-mappings/realm", token)}
    missing = [by_name[n] for n in hw_group_roles() if n not in have]
    if missing:
        call("POST", f"/groups/{group['id']}/role-mappings/realm", token, missing)
        print(f"group {HW_GROUP}: {len(missing)} roles added")

    for u in TEST_USERS:
        found = call("GET", f"/users?username={u['username']}&exact=true", token)
        if found:
            continue
        password = env.get(u["password_env"])
        if not password:
            print(f"user {u['username']}: skipped, {u['password_env']} is not in .env")
            continue
        call("POST", "/users", token, {
            "username": u["username"], "enabled": True, "firstName": u["firstName"],
            "lastName": u["lastName"], "attributes": {APP_ID_ATTRIBUTE: [APP_ID]},
            "groups": [f"/{HW_GROUP}"],
            "credentials": [{"type": "password", "value": password, "temporary": False}]})
        print(f"user {u['username']}: created (password from .env {u['password_env']})")


write_file()
if "--apply" in sys.argv[1:]:
    apply()
