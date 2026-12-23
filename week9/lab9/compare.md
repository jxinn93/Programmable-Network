# Protocol Comparison — Lab 9

| | NETCONF | RESTCONF | gNMI |
|---|---|---|---|
| **Transport and port** | SSH / TCP 830 | HTTPS / TCP 443 | gRPC / TCP 9339 |
| **Encoding** | XML | JSON (RFC 7951) | Protobuf |
| **Messages for the change** | 5 RPCs (`lock`, `edit-config`, `validate`, `commit`, `unlock`) | 2 HTTP requests (`POST`, `PATCH`) | 1 RPC (`Set` with 2 updates) |
| **Bytes, both ways, for the change** | **2,081 bytes** (1,381 in + 700 out) | **1,062 bytes** (763 in + 299 out) | **194 bytes** (114 in + 80 out)* |
| **What an error looks like** | XML `<rpc-error>` (`error-type`, `error-tag`, `error-severity`, `error-path`, `error-message`, optional `error-info`) | HTTP 4xx status + JSON `ietf-restconf:errors` (`error-type`, `error-tag`, `error-path`, `error-message`) | gRPC status code (e.g., `INVALID_ARGUMENT`) + error message string with path |
| **What was all-or-nothing** | Candidate edit + validate + commit (per device; rejected edits discarded without touching `running`) | Single HTTP request only (`POST` persisted even when `PATCH` failed) | All updates inside one `Set` RPC (per device; invalid update rejected entire `Set`) |
| **Can you stage a change and apply it later?** | Yes (`candidate` datastore, `validate`, `commit`, `confirmed-commit`) | No (each request modifies `running` immediately) | No (no `candidate` datastore; `Set` applies immediately) |
| **Can you be told when something changes?** | Not used here (optional notifications / YANG-Push) | Not used here (optional SSE event streams) | Yes — built-in `Subscribe` (`STREAM`, `ON_CHANGE`) pushing updates immediately |
| **You'd choose it for…** | Safe transactional config changes needing locking, validation, and auto-rollback | Simple CRUD/web API integration and quick ad-hoc queries with standard HTTP tools | Compact config pushes and high-scale streaming telemetry |

*\*NETCONF and RESTCONF count whole messages; gNMI counts protobuf message payloads without gRPC's own framing.*

## Byte-count calculations (from `sw1.log`)

- **NETCONF** (`nc_vlan.py`, session 4 — excludes `<get-config>` 376/568 and `<close-session>` 184/140):
  - In: `222 + 526 + 230 + 177 + 226 = 1,381 bytes`
  - Out: `140 + 140 + 140 + 140 + 140 = 700 bytes`
  - Total: **`2,081 bytes`**
- **RESTCONF** (first `rc_vlan.py` run — excludes two `GET`s 233/271 and 235/279):
  - In: `373 + 390 = 763 bytes`
  - Out: `175 + 124 = 299 bytes`
  - Total: **`1,062 bytes`**
- **gNMI** (first `gn_vlan.py` run — excludes two `Capabilities` 0/56 and `Get` 66/202):
  - In: `114 bytes`
  - Out: `80 bytes`
  - Total: **`194 bytes`**

## Analysis

- **Which protocol used the most bytes, and why?**
  **NETCONF** used the most (**2,081 bytes**) — roughly **2×** RESTCONF (1,062 bytes) and **10.7×** gNMI (194 bytes). That comes from two things: verbose XML tags, namespaces, and UUID `message-id`s, plus sending **5 separate RPC round-trips** (`lock`, `edit-config`, `validate`, `commit`, `unlock`) to get full transactional safety. RESTCONF is smaller (JSON in 2 requests) but still carries HTTP request/header text and string keys. gNMI packs both changes into a single compact binary Protobuf `Set` (even accounting for gRPC/HTTP2 framing not counted here, it remains much smaller).
- **Does that matter for one change?**
  No. Saving under 2 KB on an occasional config push is negligible on modern networks; safety features like `candidate`, `validate`, locks, and `confirmed-commit` matter far more than byte overhead for single changes.
- **For a counter every second from 2,000 switches?**
  Yes, hugely. Even at these tiny payload sizes, 2,000 switches/second multiplies overhead by 2,000 every single second — ~**388 KB/s** at gNMI's 194-byte scale versus ~**2.1 MB/s** (RESTCONF) or ~**4.2 MB/s** (NETCONF), before counting gRPC/TLS/TCP headers or repeated polling requests. On top of smaller binary payloads, gNMI's persistent `Subscribe` stream eliminates polling completely and lets switches push only `ON_CHANGE` updates.
