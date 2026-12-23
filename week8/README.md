1.Why is an interface's type an identityref instead of an enumeration? What can IANA do without changing ietf-interfaces?

An identityref allows other YANG modules to define additional interface types using identities derived from a base identity. IANA can add new interface-type identities in its own module without modifying the original ietf-interfaces module.

2. Why is IPv4 added using a separate module's augment?

It keeps ietf-interfaces independent of specific network-layer protocols. A separate IPv4 module can extend the interface model with IPv4-specific configuration and state. This makes the model more modular and reusable.

3. Why is interfaces.json valid as configuration but invalid as full device data?

The file contains the configuration information but is missing mandatory operational state leaves, such as oper-status and if-index. The network device supplies these values based on its actual interface status and operation.

4. Which mistakes does pyang --strict find, and which only yanglint? Why?
- pyang --strict checks the YANG model itself, including syntax, schema structure, type definitions, and model consistency.
- yanglint validates actual data against the YANG model. It can detect invalid values, missing mandatory data, failed must conditions, invalid leafrefs, and configuration/state violations.
pyang cannot find data-instance errors because it checks the model, not the JSON data files.

5. Which breaking change did --check-update-from miss? What would have caught it?

The --check-update-from command missed the narrowing of the passphrase length from 8–63 to 12–63 characters. This is a backward-incompatible change because configurations with passphrases between 8 and 11 characters were valid under the old model but become invalid under the new model. Validating existing configuration data against the updated YANG model using yanglint would detect this issue.

1. Rules YANG could not express, and where they belong
YANG can check the IP address format and prefix length, but it cannot easily check whether an IP prefix contains host bits or whether a rule conflicts with live network data. For example, my YANG model accepted 10.64.40.5/24, but the lab API rejected it with a 422 error. These checks are better handled by Python or the API because they can perform IP calculations and check the actual network data.
2. How one shared model can check the owner's address block
Instead of hardcoding 10.64. into the model, a shared class model can use a must rule to compare the second octet of the source and destination addresses with the last two digits of student-id-last4. For example, student ID ending in 4964 should only allow addresses from 10.64.0.0/16. Another way is to create a student list where each student has their own allowed IP block.
3. Three things in Week 7's API that would be config false
Three examples are the server-generated ACL entry id, the built-in VLAN 1 managed by the API, and the automatically generated audit record fields such as seq and time. These values are controlled by the server rather than configured by the network administrator.
4. What YANG validation tells the client that Week 7's 422 could not
Week 7's 422 error only returned an error message after the client sent a request to the API. YANG validation can detect mistakes locally before sending the request. It can also show the exact data path and explain which validation rule failed, such as an invalid number range or text pattern.
5. Which G4 change would break clients, and why Revision 2 didn't
Increasing min-elements from 6 to 8 in my scratch model would break compatibility because existing configurations with only 6 VLANs would no longer pass validation. My Revision 2 did not break sync.py because I only added an optional log field. Existing configurations can still work without providing this new field.
6. Measured round-trip time (RTT) per entry
Round-trip time is operational state, not configuration, because it is measured by the network rather than set by an administrator. In YANG, it should be marked with config false and retrieved from the operational datastore.



AI declaration:
I used ChatGPT (Level 3 – Open) to help explain YANG concepts, write and review the YANG model, troubleshoot errors, and improve the README documentation. I tested the commands and configurations myself.
