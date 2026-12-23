# Lab 9 Notes

## Step 1 — NETCONF by Hand

- **Session ID:** `3` 
- **Candidate datastore capability:** `urn:ietf:params:netconf:capability:candidate:1.0`
- **Confirmed commit capability:** `urn:ietf:params:netconf:capability:confirmed-commit:1.1`
- **Other capabilities:** `base:1.0`, `base:1.1`, `validate:1.1`, `rollback-on-error:1.0` *(note: `writable-running:1.0` is **not** advertised)*
- **Module implemented:** `example-vlans` (`urn:example:vlans?module=example-vlans&revision=2026-11-27`)
- **`<get-config>` vs `<get>`:**
  - `<get-config>` (`message-id="1"`) returned stored config only: `<vlans>` (`1 default`, `10 users`) and `<ports>` (`eth1`/`eth2` access-vlan 10, `eth3` free, `eth4` `enabled=false`, `uplink` trunk-vlans 10).
  - `<get>` (`message-id="2"`, subtree filter on `<ports>`) returned that config **plus** `<oper-status>`: `eth1`, `eth2`, `eth3`, and `uplink` are `up`; `eth4` is `down`.
  - **Why:** `<oper-status>` is live operational state (`config false`), not stored configuration (`config true`), so `<get-config>` omits it.
- **Purpose of `message-id`:** Matches each `<rpc-reply>` to the exact `<rpc>` request that triggered it (essential for pipelining requests or tracing logs).
- **`sw1.log` (session 3):** `<get-config>` 128 B in / 771 B out; `<get>` 153 B in / 763 B out; `<close-session>` 92 B in / 96 B out.

## Step 2 — NETCONF from Python

- **First run (`python3 nc_vlan.py`, session 4):** Negotiated `base:1.1, chunked framing`. Sent `<lock>`, `<edit-config>` (on `candidate`), `<validate>`, `<commit>`, `<unlock>`, then `<get-config>` to verify VLAN 30 (`cameras`) and `eth3` (`access-vlan` 30).
  - Whole-RPC byte counts from `sw1.log` for the change:
    - `<lock>`: 222 B in, 140 B out
    - `<edit-config>`: 526 B in, 140 B out
    - `<validate>`: 230 B in, 140 B out
    - `<commit>`: 177 B in, 140 B out
    - `<unlock>`: 226 B in, 140 B out
    - *(Total for change: 1,381 B in + 700 B out = **2,081 bytes** across 5 RPCs; excludes `<get-config>` 376/568 B and `<close-session>` 184/140 B.)*

1. **Re-run `python3 nc_vlan.py` (session 5):** Succeeded silently (`ok`) with identical byte counts. `merge` is idempotent — it ensures the config matches the request whether VLAN 30 already exists or not.
2. **`--op create` (session 6):** `<edit-config>` failed with `error-type: application`, `error-tag: data-exists`, `error-path: /example-vlans:vlans/vlan[id='30']` — `Node "vlan" to be created already exists.` Script sent `<discard-changes>` and `<unlock>`; nothing committed. Useful when you want to fail loudly instead of silently touching/overwriting an existing resource (like an already-used VLAN ID).
3. **`--name Cameras` (session 7):** Failed during `<edit-config>` (before `<validate>` or `<commit>`) with `error-type: application`, `error-tag: invalid-value`, `error-path: /example-vlans:vlans/vlan[id='30']/name` — `Unsatisfied pattern - "Cameras" does not conform to "[a-z][a-z0-9-]*".` The capital `C` violated the Week 8 YANG `pattern` rule. Script sent `<discard-changes>`; **nothing was committed**.
4. **`--target running` (session 8):** `<edit-config>` failed with `error-type: protocol`, `error-tag: operation-not-supported` — `This device has no :writable-running capability: edit the candidate, then commit.` Matches Step 1's `<hello>`, which advertised `:candidate:1.0` without `:writable-running:1.0`. Script sent `<discard-changes>`; nothing committed.
5. **Locks (session 9 holding lock for 120 s):**
   - `python3 nc_vlan.py` (session 10): `<lock>` failed with `error-type: protocol`, `error-tag: lock-denied` — `Lock failed: the candidate is already locked by session 9.` (`<error-info><session-id>9</session-id></error-info>` tells you exactly which session holds it).
   - `python3 rc_vlan.py`: `POST /restconf/data/example-vlans:vlans` returned **`409 Conflict`** with `error-type: protocol`, `error-tag: in-use` — `The candidate datastore is locked by NETCONF session 9.` RESTCONF was blocked because the lock protects the shared datastore across protocols.
6. **Confirmed commit (`--delete` session 11, `--confirmed 60` session 12 & 13):**
   - Session 12 committed at `09:34:31` with `<commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>`. `curl` returned **`200`** at `09:34:58`, `09:35:08`, and `09:35:28`.
   - At `09:35:31` (after 60 s): `ROLLBACK: no confirming commit within 60 s — running restored to what it was before the confirmed commit`. Both the script's post-timeout `<get-config>` (454 B out, down from 568 B) and `curl` at `09:35:43` (**`404`**) confirmed VLAN 30 was gone.
   - Session 13 + `Ctrl-C` (session ended at `09:36:33`, ~5 s after committing): `sw1.log` logged `ROLLBACK: session 13 ended before confirming its commit — running restored to what it was before the confirmed commit`. Closing an unconfirmed session triggers an **immediate** rollback without waiting for the remaining timeout.
   - Reset cleanly with `python3 nc_vlan.py --delete` (session 14).

## Step 3 — RESTCONF

- **Discovery & reads (`curl`):**
  - `/.well-known/host-meta` returned an XRD document pointing to `<Link rel='restconf' href='/restconf'/>`.
  - `/restconf` returned `data`, `operations`, and `yang-library-version: "2019-01-04"`.
  - `/restconf/data/example-vlans:ports/port=eth4/oper-status` returned `{"example-vlans:oper-status": "down"}`.
- **What `?content=config` left out:** The read-only operational state leaf `member-count` (`0` on VLAN 1, `3` on VLAN 10). Only config fields (`id` and `name`) were returned.
- **First run (`python3 rc_vlan.py`):** Two separate HTTP requests changed `running` immediately:
  - `POST /restconf/data/example-vlans:vlans` → `201 Created` with `Location: /restconf/data/example-vlans:vlans/vlan=30` (`373 bytes in, 175 bytes out` in `sw1.log`).
  - `PATCH /restconf/data/example-vlans:ports/port=eth3` → `204 No Content` (`390 bytes in, 124 bytes out` in `sw1.log`).
  - *(Total for the change: 763 B in + 299 B out = **1,062 bytes** across 2 requests; excludes the two follow-up `GET`s.)*
- **Second `python3 rc_vlan.py`:** Returned **`409 Conflict`** (`data-exists`, `Node "vlan" to be created already exists.`). RESTCONF `POST` behaves like NETCONF's **`create`** operation (`nc:operation="create"`), not `merge`.
- **`--name Cameras` error vs Step 2 `<rpc-error>`:** Returned **`400 Bad Request`** with JSON under `ietf-restconf:errors.error[0]`:
  - Matching fields (identical names and values to Step 2's XML `<rpc-error>`): **`error-type`** (`"application"`), **`error-tag`** (`"invalid-value"`), **`error-path`** (`"/example-vlans:vlans/vlan[id='30']/name"`), and **`error-message`** (`"Unsatisfied pattern - \"Cameras\" does not conform to \"[a-z][a-z0-9-]*\"."`).
  - Difference: RESTCONF omits `<error-severity>` since the HTTP `400` status code already signals an error.
- **`--port eth9` failure:**
  - `POST /vlans` succeeded (`201 Created`, `running changed`), then `PATCH /ports/port=eth9` failed (`404 Not Found`, `data-missing`).
  - **Is VLAN 30 still there?** Yes — `curl` returned `{"id": 30, "name": "cameras", "member-count": 0}`.
  - **Cleanup needed:** The client has to detect the failed second request and manually send `DELETE /restconf/data/example-vlans:vlans/vlan=30` to undo the first one.
  - **What another client could see meanwhile:** A half-applied config — an orphaned VLAN 30 with `member-count: 0` live in `running` and no port assigned to it.
- **Cleanup:** `python3 rc_vlan.py --delete` returned `404 Not Found` for `eth3/access-vlan` (expected, since `eth3` was untouched) and `204 No Content` for `vlan=30`.

## Step 4 — gNMI

- **Capabilities:**
  - Model: `example-vlans` (`WIC2005 course`, version `2026-11-27`)
  - Encodings: `json`, `json_ietf`
  - gNMI version: `0.8.0`
  - *(Note: `sw1.log` shows `Capabilities` twice per run because `pygnmi` sends one automatically on connect — both `0 bytes in, 56 bytes out`.)*
- **First run (`python3 gn_vlan.py`):** One `Set` RPC carried both updates (`/vlans/vlan[id=30]` and `/ports/port[name=eth3]`), followed by a `Get`.
  - `Set response` returned `op: "UPDATE"` for both paths.
  - Byte count from `sw1.log` for the change (`Set` only, excluding `Capabilities` and `Get`): **`114 bytes in, 80 bytes out` = `194 bytes` total** (protobuf message size, excluding gRPC framing).
- **Cleanup (`--delete`):** Single `Set` with 2 deletes (`79 bytes in, 95 bytes out`).
- **`--also-bad` (VLAN 30 + `eth3` + VLAN 5000):**
  - gRPC status returned: **`INVALID_ARGUMENT`** — `Unsatisfied range - value "5000" is out of the allowed range. (path /example-vlans:vlans/vlan[id='5000']/id)`.
  - **Were the two good updates applied?** **No.** `sw1.log` logged `Set — nothing applied`, and the follow-up `Get` showed only VLANs `1` (`default`) and `10` (`users`) with no `access-vlan` on `eth3`.
  - **Comparison with Step 3 part 3 (`rc_vlan.py --port eth9`):** RESTCONF sent two separate HTTP requests, so the first (`POST`) stayed live when the second (`PATCH`) failed — leaving an orphaned VLAN 30. gNMI bundled all three updates into one atomic `Set` RPC, so the single invalid item caused the entire change to be rejected cleanly.
- **Streaming telemetry (shared datastore across protocols):**
  - **Subscribe to `/ports/port[name=eth3]/oper-status` (`STREAM`, `ON_CHANGE`, `json_ietf`):** Immediately delivered `val: "up"` with `"sync_response": true`. After RESTCONF `PATCH` set `enabled: false` (`10:21:02`), Terminal 3 immediately received `val: "down"`; after `enabled: true` (`10:21:09`), it immediately received `val: "up"` — no polling needed.
  - **Subscribe to `/vlans` + `python3 nc_vlan.py` (session 15):** Initial `sync_response: true` sent all leaves for VLANs `1` and `10` (`id`, `member-count`, `name`). As soon as NETCONF committed VLAN 30 at `10:22:28`, Terminal 3 immediately received the three new leaves:
    - `vlans/vlan[id=30]/id`: `30`
    - `vlans/vlan[id=30]/member-count`: `1`
    - `vlans/vlan[id=30]/name`: `"cameras"`
- **Cleanup:** Reset with `python3 nc_vlan.py --delete` (session 16). *(Only leftover detail: `eth3` now explicitly stores `<enabled>true</enabled>` from the RESTCONF test; VLAN 30 and `access-vlan` are gone.)*

## Step 6 — Two Switches

- **Unsafe script (`two_switches.py`):** `sw1` committed VLAN 30 (`cameras`), then `sw2` failed with `data-exists: Node "vlan" to be created already exists.` because of `legacy-printers`. Each switch's commit was atomic on its own, leaving the network split (`sw1` cameras, `sw2` legacy-printers). Reset `sw1` with `python3 nc_vlan.py --delete` (session 19).
- **Safe script (`two_switches_safe.py`) — three runs:**
  - **`safe-1.txt` (initial state):** `sw1` locked, edited, and validated; `sw2` failed in Phase 1 (`Prepare`) with `data-exists`. Phase 2 (`Decide`) discarded changes and unlocked both. Neither switch changed (`sw1`: no VLAN 30; `sw2`: `legacy-printers`).
  - **`safe-2.txt` (after deleting `sw2` VLAN 30 via RESTCONF, run with `--no-confirm`):** Both switches prepared and ran a 30 s confirmed commit (`sw1` session 22, `sw2` session 5; checked at `10:54:18`–`10:54:19`). At `10:54:48`, both logged `ROLLBACK: no confirming commit within 30 s — running restored to what it was before the confirmed commit`. Both ended with `no VLAN 30`.
  - **`safe-3.txt` (real run, `sw1` session 25, `sw2` session 8):** Both prepared, ran confirmed commit (`10:56:00`), passed `check()`, confirmed with plain `<commit/>` (`10:56:01`), and unlocked. Both ended with `VLAN 30 is cameras`.
  - *(Extra check at `11:07:40`: re-running failed in Phase 1 on `sw1` with `data-exists`; `sw2`'s `discard()` got `operation-failed: Unlock failed: this session doesn't hold the candidate lock.`, which was caught cleanly so nothing broke or changed.)*

### Step 6 questions

- **Could you write this script with RESTCONF alone? What's missing?**
  No. Standard RESTCONF has no `candidate` datastore to stage and validate edits before making them live, no cross-session datastore locks, and no `confirmed-commit` auto-rollback timer.
- **With gNMI alone? What does its atomic `Set` give you, and what doesn't it?**
  Atomic `Set` guarantees all-or-nothing **within a single switch** (either every update in that `Set` applies or none do). It does *not* provide transactions across multiple switches, a `candidate`/validation staging phase before applying, datastore locking, or a `confirmed-commit` rollback timer if another switch or the coordinator fails.
- **Script crashes between phase 3 and phase 4 — what happens to the switches, and why?**
  Both switches have pending confirmed commits tied to their open NETCONF sessions. When the script crashes and those SSH sessions drop (or when the 30 s `confirm-timeout` expires), **both switches automatically roll back** to their pre-commit config, leaving the network consistent.
- **Script crashes after confirming `sw1` but before confirming `sw2`?**
  `sw1` keeps VLAN 30 permanently (it was already confirmed), while `sw2` rolls back when its session drops or the timer expires. The network is left **inconsistent/split**. Single-device confirmed commits shrink the failure window dramatically, but cannot completely eliminate it on their own without persistent orchestrator state and a reconciliation step.

## Wrap-up

1. **The switch's hello offered `base:1.1`, but the hand-typed session used `]]>]]>`. Why? What does `ncclient` use?**
   In Step 1, our hand-typed client `<hello>` only advertised `base:1.0`, so `sw1` fell back to NETCONF 1.0 end-of-message framing (`]]>]]>`) — easy to type manually (`sw1.log` logged `base:1.0, ]]>]]> framing`). `ncclient` advertises `base:1.1`, so it negotiates NETCONF 1.1 **chunked framing** (`sw1.log` logged `base:1.1, chunked framing`), which sends byte lengths per chunk so payload text containing `]]>]]>` can't break message boundaries.
2. **When would you rather get `create`'s `data-exists` error than `merge`'s silent success?**
   When provisioning something you expect to be unused (such as a new VLAN ID, VRF, or customer service) where silently merging could collide with or alter existing live config — exactly like `sw2`'s `legacy-printers` VLAN 30 in Step 6.
3. **RESTCONF applied half your change in Step 3; gNMI applied none of it in Step 4. Which behaviour does automation that runs again and again want, and why?**
   Repeated automation wants **all-or-nothing (gNMI's atomic `Set`, or NETCONF's `candidate` + `commit`)**. Partial failures leave orphaned/half-configured state (configuration drift) that can affect live traffic, break subsequent runs, and force scripts to maintain brittle manual cleanup logic.
4. **The lock in Step 2 stopped RESTCONF too. Why must a device's locks apply across all its protocols?**
   NETCONF, RESTCONF, and gNMI all read and write the **same underlying datastore**. If a lock taken over NETCONF didn't block RESTCONF or gNMI, another client could edit `running` mid-transaction and cause race conditions or corrupt the staged change.
5. **Where in Week 10's automation at scale would you use a confirmed commit?**
   On **reachability- and service-critical changes** pushed across fleets (e.g., management interface settings, ACLs/firewall rules, BGP/OSPF routing policies, or uplink trunks) and multi-device coordinated rollouts — so if a bad change locks out management access or fails post-change health checks, devices automatically revert to the last working config.
