LAB 7 --Wrapup
1. What does docker network inspect apilab show, and how is it built from Week 6's building blocks?
The apilab network uses the bridge driver with subnet 172.21.0.0/16 and gateway 172.21.0.1. It connects two containers: api (172.21.0.2) and client (172.21.0.3).
It is built using Week 6's Linux network namespaces, virtual Ethernet (veth) pairs, and Linux bridge. These allow both containers to communicate within the same Docker network.

2. For each status code in Step 2, what should a client do next — and which should it never retry?
- 400: Fix the request.
- 401: Log in again to get a new token.
- 403: Check permissions.
- 404: Check the URL or resource.
- 405: Use the correct HTTP method.
- 409: Resolve the conflict.
- 422: Fix the invalid data.
- 429: Wait before retrying.
- 503: Wait and retry later.
Do not retry 400, 403, 404, 405, 409, or 422 without fixing the problem first.

3. Why did retry_naive.py create duplicates, and how does your fix prevent them? Why must the Idempotency-Key be chosen once?
retry_naive.py created duplicates because POST requests could create entries even when the client did not receive a response. Retrying created another entry.
My fix uses the same Idempotency-Key for every retry. The key must be chosen before the first attempt so the server recognizes every retry as the same request. f a new key is generated inside the retry loop, the server treats each attempt as a different operation, so duplicate entries can still be created.

4. How many requests did inventory.py send, and why more than the number of pages?
Step 5 sent 36 requests and Step 6 sent 42 requests to retrieve 264 devices. The API needed at least 27 pages, but extra requests were needed for login, rate limits, server errors, and expired tokens.

5. What did you find in the OpenAPI document that you'd never have guessed?
I found that the device API supports filtering by site and has a maximum page limit of 50. It also uses cursor-based pagination. The ACL API supports Idempotency-Key, while VLAN 1 cannot be deleted.

Assg 7: E4

## 1. How `sync.py` decides what to change

`sync.py` reads `intent.yaml` (what I want) and asks the API for its current setup (`GET`). Then `build_plan()` compares both sides:

* **Created VLAN (`VLAN 30 — guests`):** It is in `intent.yaml` but missing on the API, so `sync.py` adds it to the create list and sends `PUT /api/v1/vlans/30`.
* **Deleted VLAN (`VLAN 99 — old-guest`):** It is on the API but not in `intent.yaml` (and it is not VLAN 1, which belongs to the system), so `sync.py` sends `DELETE /api/v1/vlans/99`. *(If a VLAN has the same ID on both sides but a different name, `sync.py` sends `PUT` to rename it.)*
* **ACL entry (`deny tcp 10.64.30.0/24 -> 10.64.20.0/24 port 22`, `guests-no-ssh`):** Because the API creates the ID numbers for ACL rules, `sync.py` compares the 6 rule details (`action`, `src`, `dst`, `protocol`, `port`, `description`). Since this rule was not on the API, `sync.py` sends `POST /api/v1/acl/entries`.

---

## 2. Why each request is safe (or not safe) to retry

When the API is slow (`503`), drops a reply, or hits rate limits (`429`), `Client.request()` only retries requests marked as safe:

* **`GET` (read VLANs and ACLs):** **Safe to retry.** Reading data never changes anything on the server.
* **`PUT` (create or rename a VLAN):** **Safe to retry.** Setting VLAN 30 to `guests` once or five times leaves the server in the exact same state.
* **`DELETE` (delete a VLAN or ACL):** **Safe to retry.** Deleting something that is already deleted changes nothing.
* **`POST /api/v1/acl/entries` with `Idempotency-Key`:** **Safe to retry.** The key tells the server, "I already sent this rule, do not make a duplicate."
* **`POST /api/v1/acl/entries` without `Idempotency-Key`:** **Not safe to retry.** If the server created the rule and only the reply got lost, sending it again would create duplicate rules. My script refuses to retry a `POST` without a key.
* **`POST /api/v1/auth/token` (login):** **Safe to retry.** Getting a new login token does not change any VLANs or ACLs.

---

## 3. `PUT` for VLANs vs. `POST` + `Idempotency-Key` for ACLs

* **How this changed my design:** VLANs use fixed ID numbers (`10`, `20`, `30`...), so `sync.py` matches them by ID and uses `PUT`. ACLs do not have an ID until the server creates them, so `sync.py` must compare all 6 rule fields instead of IDs, and attach an `Idempotency-Key` header before calling `POST`.
* **How I choose each `Idempotency-Key`:** `apply_plan()` creates one random UUID (`uuid.uuid4()`) for each new ACL rule before sending it, and reuses that exact same key if that request fails and retries.
* **What goes wrong with a new key on every attempt:** If the server creates the ACL rule (`201 Created`) and the reply gets dropped, retrying with a new key makes the server think it is a brand-new request, creating duplicate ACL rules.
* **What goes wrong with the same key on every run:** If you later delete an ACL rule and run `sync.py` again to re-add it, the server will see the old key from the earlier run, assume it already did the work, and skip creating the rule.

---

## 4. What happens if two people run `sync.py` at the same time

If two people run `sync.py` at the exact same moment with different `intent.yaml` files:

* **Overwritten changes:** Both scripts read the old state first. Whoever sends `PUT` last overwrites the other person's VLAN names.
* **Mixed rules:** Both scripts add and delete their own ACLs, leaving the API with a messy mix of both files instead of one clean setup.
* **Crash on delete:** If both scripts try to delete VLAN 99 at the same time, the first one succeeds (`204`) and the second one gets an error (`404 Not Found`) and stops.

**What the API needs to make this safe:**
1. **Version checks (`ETag` / `If-Match`):** Every read returns a version number, and writes fail (`409 Conflict` or `412`) if someone else changed the data first.
2. **A lock or all-in-one endpoint:** Either lock the API while one sync is running, or let the client send the whole `intent.yaml` in one request so the server updates everything together.

---

## 5. Where credentials live and how they stay out of the repo

* **Where they live:** `LAB_USERNAME` and `LAB_PASSWORD` are stored only in terminal environment variables (`export LAB_USERNAME=... LAB_PASSWORD=...`), and the login token stays only in memory (`self.token`) while the script runs.
* **How I kept them out of Git:**
  * `sync.py` reads `os.environ` at runtime—no password or token is written in the code or `intent.yaml`.
  * `sync.py` never prints passwords or tokens to the screen, so none of the saved files in `evidence/` contain secrets.
  * Before pushing to Git, I checked all files with `grep` to make sure no password or `Bearer` token was inside the folder.
