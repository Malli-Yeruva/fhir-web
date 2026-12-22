"""Test locations, teams and health workers for the OpenSRP app login (branch keycloak-login).

  python3 -I make_test_tree.py     create or update them on HAPI (localhost:8085); safe to run again

What it makes (fixed ids, so re-running updates instead of duplicating):

  India (Location/india, already there, level 0)
  └─ Test District (level 1)
     └─ Test PHC (level 2)
        ├─ Village A (level 3)  ← served by Team A ← health worker hw1 (care team A)
        └─ Village B (level 3)  ← served by Team B ← health worker hw2 (care team B)

The FHIR Gateway's practitioner details (onaio/fhir-gateway-extension PractitionerDetailsEndpointHelper)
find a user's Practitioner by identifier = Keycloak user id, then their CareTeams (participant),
Organizations (PractitionerRole.organization, CareTeam.managingOrganization) and Locations
(OrganizationAffiliation.location of those organizations). The app tags each record it creates with
those location ids; the gateway (sync strategy Location) then only gives each user records tagged with
their own villages.

Keycloak user ids are read with the admin login in .env (users come from make_realm.py --apply).
Practitioner records follow fhir-web's format (identifier "official" = own id, "secondary" KUID =
Keycloak user id), so fhir-web's user pages show them.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
FHIR = "http://localhost:8085/fhir"
KEYCLOAK = "http://localhost:8180/auth"
REALM = "fhir"

LEVEL = "https://smartregister.org/codes/administrative-level"
JURISDICTION = {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/location-physical-type",
                            "code": "jdn", "display": "Jurisdiction"}]}
ASSIGNED = {"coding": [{"system": "http://snomed.info/sct", "code": "405623001",
                        "display": "Assigned practitioner"}]}
KUID = {"coding": [{"system": "http://hl7.org/fhir/identifier-type", "code": "KUID",
                    "display": "Keycloak user ID"}], "text": "Keycloak user ID"}

LOCATIONS = [  # id, name, level, parent
    ("test-district", "Test District", 1, "india"),
    ("test-phc", "Test PHC", 2, "test-district"),
    ("test-village-a", "Village A", 3, "test-phc"),
    ("test-village-b", "Village B", 3, "test-phc"),
]
TEAMS = [  # team id, name, villages, keycloak username
    ("test-team-a", "Team A", ["test-village-a"], "hw1"),
    ("test-team-b", "Team B", ["test-village-b"], "hw2"),
]


def read_env():
    env = {}
    with open(os.path.join(HERE, ".env")) as f:
        for line in f:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.rstrip("\n").split("=", 1)
                env[k.strip()] = v
    return env


def http(method, url, body=None, form=None, token=None):
    is_fhir = url.startswith(FHIR)
    headers = {"Accept": "application/fhir+json" if is_fhir else "application/json"}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/fhir+json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req) as r:
        text = r.read().decode()
        return json.loads(text) if text else None


def keycloak_user_ids():
    env = read_env()
    token = http("POST", f"{KEYCLOAK}/realms/master/protocol/openid-connect/token", form={
        "client_id": "admin-cli", "grant_type": "password",
        "username": env["KEYCLOAK_ADMIN"], "password": env["KEYCLOAK_ADMIN_PASSWORD"]})["access_token"]
    ids = {}
    for _, _, _, username in TEAMS:
        found = http("GET", f"{KEYCLOAK}/admin/realms/{REALM}/users?username={username}&exact=true",
                     token=token)
        if not found:
            raise SystemExit(f"Keycloak user {username} not found: run make_realm.py --apply first")
        ids[username] = found[0]["id"]
    return ids


def careteam_has_others(careteam_id, prac_id):
    """True when members were added in fhir-web; then the care team is left as it is."""
    try:
        ct = http("GET", f"{FHIR}/CareTeam/{careteam_id}")
    except urllib.error.HTTPError:
        return False
    members = {p.get("member", {}).get("reference") for p in ct.get("participant", [])}
    return bool(members - {f"Practitioner/{prac_id}"})


def put(resource):
    http("PUT", f"{FHIR}/{resource['resourceType']}/{resource['id']}", body=resource)
    name = resource.get("name") or resource["id"]
    if isinstance(name, list):
        name = " ".join(name[0].get("given", []) + [name[0].get("family", "")])
    print(f"{resource['resourceType']}/{resource['id']}  {name}")


def main():
    users = keycloak_user_ids()
    for lid, name, level, parent in LOCATIONS:
        put({"resourceType": "Location", "id": lid, "status": "active", "name": name,
             "type": [{"coding": [{"system": LEVEL, "code": str(level), "display": f"Level {level}"}]}],
             "physicalType": JURISDICTION, "partOf": {"reference": f"Location/{parent}"}})

    for team_id, team_name, villages, username in TEAMS:
        kc_id = users[username]
        # Same Keycloak user -> same Practitioner id on every run
        prac_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"keycloak/{REALM}/{kc_id}/practitioner"))
        letter = team_name[-1]
        put({"resourceType": "Organization", "id": team_id, "active": True, "name": team_name,
             "type": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/organization-type",
                                   "code": "team", "display": "Organizational team"}]}]})
        put({"resourceType": "OrganizationAffiliation", "id": f"{team_id}-villages", "active": True,
             "organization": {"reference": f"Organization/{team_id}"},
             "location": [{"reference": f"Location/{v}"} for v in villages]})
        put({"resourceType": "Practitioner", "id": prac_id, "active": True,
             "identifier": [{"use": "official", "value": prac_id},
                            {"use": "secondary", "type": KUID, "value": kc_id}],
             "name": [{"use": "official", "given": ["Asha"], "family": f"Test {letter}"}]})
        # display names: fhir-web shows them in its team and care team pages
        put({"resourceType": "PractitionerRole", "id": f"{prac_id[:8]}-{team_id}", "active": True,
             "practitioner": {"reference": f"Practitioner/{prac_id}", "display": f"Asha Test {letter}"},
             "organization": {"reference": f"Organization/{team_id}", "display": team_name},
             "code": [ASSIGNED]})
        if not careteam_has_others(f"{team_id}-careteam", prac_id):
            put({"resourceType": "CareTeam", "id": f"{team_id}-careteam", "status": "active",
                 "name": f"Care team {letter}",
                 "participant": [{"member": {"reference": f"Practitioner/{prac_id}",
                                             "display": f"Asha Test {letter}"}}],
                 "managingOrganization": [{"reference": f"Organization/{team_id}", "display": team_name}]})
        put({"resourceType": "Group", "id": f"{prac_id[:8]}-practitioner-group", "active": True,
             "type": "practitioner", "actual": True, "code": ASSIGNED, "name": f"Asha Test {letter}",
             "member": [{"entity": {"reference": f"Practitioner/{prac_id}"}}]})


if __name__ == "__main__":
    main()
