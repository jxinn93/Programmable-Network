#!/usr/bin/env python3
"""Week 7 assignment: make the lab API match intent.yaml."""

import argparse
import os
import random
import sys
import time
import uuid

import requests
import yaml
from validate import validate

API = os.environ.get("LAB_API_URL", "http://api:8000")


class Client:
    """A resilient, logged-in session with the lab API."""

    def __init__(self):
        self.token = None
        self.requests = 0

    def login(self):
        """Get a fresh token using credentials from the environment."""
        try:
            user = os.environ["LAB_USERNAME"]
            password = os.environ["LAB_PASSWORD"]
        except KeyError:
            sys.exit("Set LAB_USERNAME and LAB_PASSWORD in the environment first.")

        retries = 0
        while True:
            self.requests += 1
            try:
                r = requests.post(
                    f"{API}/api/v1/auth/token",
                    json={"username": user, "password": password},
                    timeout=5,
                )
            except (requests.ConnectionError, requests.Timeout) as e:
                retries += 1
                if retries >= 12:
                    raise RuntimeError(f"Login failed after 6 attempts: {type(e).__name__}")
                wait = min(2 ** (retries - 1), 4) + random.uniform(0, 0.5)
                print(f"[login] No response, retrying in {wait:.2f}s...")
                time.sleep(wait)
                continue

            if r.status_code == 429:
                wait = float(r.headers.get("Retry-After", "1"))
                print(f"[login] Rate limited (429), waiting {wait}s...")
                time.sleep(wait)
                continue

            if r.status_code == 503:
                retries += 1
                if retries >= 12:
                    r.raise_for_status()
                wait = min(2 ** (retries - 1), 4) + random.uniform(0, 0.5)
                print(f"[login] Server unavailable (503), retrying in {wait:.2f}s...")
                time.sleep(wait)
                continue

            r.raise_for_status()
            self.token = r.json()["token"]
            print(f"Logged in as {user}")
            return

    def request(self, method, url, json_body=None, idempotency_key=None):
        """Send an HTTP request with automatic auth refresh, rate-limit handling, and safe retries."""
        if self.token is None:
            self.login()

        method = method.upper()
        # Only retry on 503 / lost response if the operation is safe to repeat
        safe_to_retry = method in ("GET", "PUT", "DELETE") or (
            method == "POST" and idempotency_key is not None
        )

        retries = 0
        while True:
            headers = {"Authorization": f"Bearer {self.token}"}
            if idempotency_key is not None:
                headers["Idempotency-Key"] = idempotency_key

            self.requests += 1
            try:
                r = requests.request(
                    method, url, headers=headers, json=json_body, timeout=5
                )
            except (requests.ConnectionError, requests.Timeout) as e:
                if not safe_to_retry:
                    raise RuntimeError(
                        f"Unsafe to retry {method} {url} after {type(e).__name__}"
                    )
                retries += 1
                if retries >= 12:
                    raise RuntimeError(
                        f"{method} {url} failed after 6 attempts: {type(e).__name__}"
                    )
                wait = min(2 ** (retries - 1), 4) + random.uniform(0, 0.5)
                print(f"[{method} {url}] No response, retrying in {wait:.2f}s...")
                time.sleep(wait)
                continue

            if r.status_code == 401:
                print(f"[{method} {url}] Token expired (401). Logging in again...")
                self.login()
                continue

            if r.status_code == 429:
                wait = float(r.headers.get("Retry-After", "1"))
                print(f"[{method} {url}] Rate limited (429). Waiting {wait}s...")
                time.sleep(wait)
                continue

            if r.status_code == 503:
                if not safe_to_retry:
                    r.raise_for_status()
                retries += 1
                if retries >= 12:
                    r.raise_for_status()
                wait = min(2 ** (retries - 1), 4) + random.uniform(0, 0.5)
                print(f"[{method} {url}] Server unavailable (503). Retrying in {wait:.2f}s...")
                time.sleep(wait)
                continue

            r.raise_for_status()
            return r

    def get_all(self, url):
        """Fetch all items from a paginated (or plain list) endpoint."""
        items = []
        next_url = url
        while next_url:
            r = self.request("GET", next_url)
            data = r.json()
            if isinstance(data, list):
                items.extend(data)
                break
            items.extend(data.get("items", []))
            next_url = data.get("next")
            if next_url and next_url.startswith("/"):
                next_url = f"{API}{next_url}"
        return items


def acl_signature(entry):
    """Turn an ACL entry into a comparable tuple (ignoring server-assigned id)."""
    return (
        entry.get("action"),
        entry.get("src"),
        entry.get("dst"),
        entry.get("protocol"),
        entry.get("port"),
        entry.get("description") or "",
    )


def build_plan(intent, current_vlans, current_acls):
    """Compare intent against current API state and return a plan dict."""
    plan = {
        "vlan_create": [],
        "vlan_update": [],
        "vlan_delete": [],
        "acl_create": [],
        "acl_delete": [],
    }

    # --- VLANs (ignore VLAN 1, which belongs to the API) ---
    desired_vlans = {v["id"]: v["name"] for v in intent.get("vlans", [])}
    actual_vlans = {v["id"]: v["name"] for v in current_vlans if v["id"] != 1}

    for vid, name in sorted(desired_vlans.items()):
        if vid not in actual_vlans:
            plan["vlan_create"].append({"id": vid, "name": name})
        elif actual_vlans[vid] != name:
            plan["vlan_update"].append({"id": vid, "old_name": actual_vlans[vid], "name": name})

    for vid, name in sorted(actual_vlans.items()):
        if vid not in desired_vlans:
            plan["vlan_delete"].append({"id": vid, "name": name})

    # --- ACLs (match one-to-one so duplicates on the API are also removed) ---
    unmatched_actual = list(current_acls)
    for desired in intent.get("acl", []):
        sig = acl_signature(desired)
        match_idx = next(
            (i for i, a in enumerate(unmatched_actual) if acl_signature(a) == sig),
            None,
        )
        if match_idx is not None:
            unmatched_actual.pop(match_idx)
        else:
            plan["acl_create"].append(desired)

    for extra in unmatched_actual:
        plan["acl_delete"].append(extra)

    return plan


def plan_is_empty(plan):
    return all(len(v) == 0 for v in plan.values())


def print_plan(plan):
    if plan_is_empty(plan):
        print("Plan: empty (API already matches intent).")
        return

    print("Plan:")
    for v in plan["vlan_create"]:
        print(f"  + CREATE VLAN {v['id']} ({v['name']})")
    for v in plan["vlan_update"]:
        print(f"  ~ UPDATE VLAN {v['id']}: {v['old_name']} -> {v['name']}")
    for v in plan["vlan_delete"]:
        print(f"  - DELETE VLAN {v['id']} ({v['name']})")
    for a in plan["acl_create"]:
        print(f"  + CREATE ACL {a['action']} {a['protocol']} {a['src']} -> {a['dst']} port={a.get('port')} ({a.get('description', '')})")
    for a in plan["acl_delete"]:
        print(f"  - DELETE ACL id={a['id']} {a['action']} {a['protocol']} {a['src']} -> {a['dst']} port={a.get('port')} ({a.get('description', '')})")


def apply_plan(client, plan):
    for v in plan["vlan_create"]:
        client.request("PUT", f"{API}/api/v1/vlans/{v['id']}", json_body={"name": v["name"]})

    for v in plan["vlan_update"]:
        client.request("PUT", f"{API}/api/v1/vlans/{v['id']}", json_body={"name": v["name"]})

    for v in plan["vlan_delete"]:
        client.request("DELETE", f"{API}/api/v1/vlans/{v['id']}")

    for a in plan["acl_delete"]:
        client.request("DELETE", f"{API}/api/v1/acl/entries/{a['id']}")

    for a in plan["acl_create"]:
        # One unique Idempotency-Key per planned creation, reused across retries of this request
        idem_key = str(uuid.uuid4())
        payload = {
            "action": a["action"],
            "src": a["src"],
            "dst": a["dst"],
            "protocol": a["protocol"],
            "description": a.get("description", ""),
        }
        if a.get("port") is not None:
            payload["port"] = a["port"]
        client.request(
            "POST",
            f"{API}/api/v1/acl/entries",
            json_body=payload,
            idempotency_key=idem_key,
        )


def main():
    parser = argparse.ArgumentParser(description="Sync lab API state to match intent.yaml")
    parser.add_argument("intent_file", help="Path to intent.yaml")
    parser.add_argument("--dry-run", action="store_true", help="Print plan without making changes")
    args = parser.parse_args()

    ok, msg = validate(args.intent_file)
    if not ok:
        print(f"INVALID: {args.intent_file}")
        print(msg)
        sys.exit(1)

    with open(args.intent_file, "r") as f:
        intent = yaml.safe_load(f)

    client = Client()

    # 1. Read current state
    current_vlans = client.get_all(f"{API}/api/v1/vlans")
    current_acls = client.get_all(f"{API}/api/v1/acl/entries")

    # 2. Plan
    plan = build_plan(intent, current_vlans, current_acls)
    print_plan(plan)

    if args.dry_run:
        print(f"Dry-run complete. No changes sent ({client.requests} requests).")
        return

    if plan_is_empty(plan):
        print(f"No writes needed ({client.requests} requests).")
        return

    # 3. Apply
    print("Applying plan...")
    apply_plan(client, plan)

    # 4. Verify
    print("Verifying final state...")
    final_vlans = client.get_all(f"{API}/api/v1/vlans")
    final_acls = client.get_all(f"{API}/api/v1/acl/entries")
    remaining = build_plan(intent, final_vlans, final_acls)

    if plan_is_empty(remaining):
        print(f"SUCCESS: API matches {args.intent_file} ({client.requests} total requests).")
    else:
        print("MISMATCH: API does not match intent after apply:")
        print_plan(remaining)
        sys.exit(1)


if __name__ == "__main__":
    main()
