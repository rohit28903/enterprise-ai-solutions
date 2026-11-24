# Trustee Attestation (KBS) — Quick Guide

[← Docs Index](../README.md)

[Trustee](https://github.com/confidential-containers/trustee) is the Confidential Containers key broker (KBS)
plus the attestation service that checks a Trust Domain's evidence. With it, a confidential pod receives a
secret only after it has proved that it runs in a TEE with the **approved initdata**, the configuration that
[confidential_containers](confidential-containers.md) publishes and that the TD's hardware measures
(MRCONFIGID on Intel® TDX).

Two optional platform components:

| Component | What |
|---|---|
| `trustee` | Trustee v0.23.0 (KBS, attestation service, reference value service) in namespace `trustee`, over HTTPS with its own CA, data on PVCs |
| `trustee_policy` | The attestation and resource policies, built from the contract's initdata digest: only a TD with that initdata gets the sandbox resources (`agtlk/…`) |

> [!WARNING]
> **In-cluster Trustee is for development and demos.** Its data lives on a node's disk and its admin token is a
> cluster Secret, so the cluster admin controls it, including the policy that decides who gets secrets.
> Against an untrusted cluster admin, run the KBS **outside** the cluster, on a machine the admin can't change,
> and point the contract at it (see [External KBS](#external-kbs-production)).

> [!NOTE]
> Off by default (`trustee_enabled: false`). Needs `cert_manager` (for the KBS certificate),
> `kata_confidential_runtime` and `confidential_containers_enabled`.

## Enable

In `global_config.yaml`:

```yaml
trustee_enabled: true
# on a cluster without TDX (kata-qemu-coco-dev), to try the flow end to end:
# trustee_allow_sample: true
```

Install in this order: Trustee first, then the contract (which pins Trustee's URL and CA into the initdata),
then the policies (which need the initdata's digest).

```bash
./toolkit_manager.sh install trustee --only
./toolkit_manager.sh install confidential_containers --only
./toolkit_manager.sh install trustee_policy --only
./toolkit_manager.sh validate trustee --only
./toolkit_manager.sh validate trustee_policy --only
```

A full `install platform` runs them in this order too.

**Re-run `trustee_policy` whenever the initdata changes**, for example a changed agent policy
(`cc_agent_policy_denied`), KBS address or CA. Otherwise TDs with the new initdata are refused.
`validate trustee_policy` reports stale policies.

## What a TD gets

1. The pod starts in a TD with the contract's initdata, which holds the KBS URL and CA (`aa.toml`, `cdh.toml`).
2. Inside the TD, the attestation agent sends its evidence to the KBS. The attestation service checks it with
   Trustee's default rules (the TDX quote and Intel's collateral, the TCB status, the TD's measurements against
   the [reference values](#tdx-reference-values)) plus one more: **a non-zero initdata that isn't approved is
   contraindicated**.
3. Before its first image pull, the TD's CDH loads the image-security policy from the KBS (the contract's
   `imageSecurityPolicyUri`, stored by `trustee_policy`), once per TD. In normal operation a TD the KBS refuses
   doesn't start its containers. This isn't a control against the host, which supplies the initdata: against the
   host, what holds is that the KBS releases nothing to a TD without an approved initdata.
4. The workload asks its local CDH for a resource, e.g. `http://127.0.0.1:8006/cdh/resource/agtlk/<type>/<tag>`.
   The KBS releases `agtlk/…` only when the token is affirming, the default policy was applied, the
   initdata is approved, and the TEE is TDX.

Store sandbox secrets under `agtlk/` with `kbs-client … config set-resource`, as the KBS admin.

## Settings

| Setting | Default | Description |
|---|---|---|
| `trustee_enabled` | `false` | Install `trustee` and `trustee_policy` |
| `trustee_namespace` | `trustee` | |
| `trustee_tls_secret` | `""` | An existing `kubernetes.io/tls` Secret (with `ca.crt`) instead of the cert-manager CA |
| `trustee_ca_duration` / `trustee_cert_duration` | `87600h` / `8760h` | CA and serving-certificate lifetimes |
| `trustee_storage_class` / `trustee_storage_size` | default / `1Gi` | PVC per Trustee service |
| `trustee_log_level` | `info` | `debug` prints full request bodies, including every TD's initdata |
| `trustee_dcap_collateral_service` | Intel PCS (`https://api.trustedservices.intel.com/sgx/certification/v4/`) | Where the attestation service fetches Intel's collateral for TDX quotes (through `https_proxy`, which install passes to it). **Development only:** a platform with pre-production CPUs is known only to Intel's sandbox PCS (`https://sbx.api.trustedservices.intel.com/sgx/certification/v4/`); its quotes are never production evidence |
| `trustee_teardown_delete_data` | `false` | Teardown also deletes the data and the CA |
| `trustee_allow_sample` | `false` | **Development only.** Accept the sample attester (no TEE) for `agtlk/…`, so coco-dev pods can fetch resources. Anyone who copies the approved initdata (it isn't secret) can then read them. Refused while a TDX-capable node exists, unless `trustee_allow_sample_force` |
| `trustee_tdx_min_tcb_date` | `""` | A TDX platform passes the hardware check only when Intel rates it `UpToDate`. For a platform whose BIOS / microcode / TDX module lags behind Intel's latest TCB recovery (`OutOfDate`), set a minimum TCB date (`YYYY-MM-DD`): an `OutOfDate` platform whose TCB date is not older is then trusted too; every other check stays. An exception: install and validate warn while it is set. TCB dates: `https://api.trustedservices.intel.com/tdx/certification/v4/tcbevaluationdatanumbers` |
| `trustee_policy_image_security_policy` | accept every image | The image-security policy (containers-policy.json format) stored at the contract's `imageSecurityPolicyUri`. Each TD loads it once, before its first image pull, so it needs a successful attestation; its rules decide which images may run. `sigstoreSigned` with a `keyPath: kbs:///…` key works as is; `signedBy` also needs a sigstore configuration in the contract's `cdh.toml` (not set today). Rules cover only images the TD pulls itself |
| `trustee_reference_values` | `auto` | `auto`: install computes the TDX reference values from a short-lived reference TD and registers them in Trustee's RVPS (nothing without a TDX node). `none`: leave RVPS alone (an external KBS's owner registers them). See [TDX reference values](#tdx-reference-values) |
| `trustee_tdx_xfam` | `["e71a060000000000"]` | Approved TD CPU-feature masks (XFAM). The default is what Kata 4.2.0 TDs report on Intel Xeon 6 (6900P); add the value for other CPU generations |
| `trustee_reference_values_refresh_days` / `trustee_reference_values_warn_days` | `180` / `300` | RVPS drops reference values 12 months after registration: install re-registers them after `refresh_days`, validate warns after `warn_days` and fails after 365 |
| `trustee_policy_repo` | `agtlk` | Resource repository of the sandbox secrets |
| `trustee_policy_extra_digests` | `[]` | More approved initdata digests (`sha384:<hex>`), e.g. per-template initdata |
| `trustee_policy_extra_rules` | `[]` | Extra Rego rules for the resource policy, e.g. another product's resources. Each defines `extra_allow if { ... }` and applies only outside `trustee_policy_repo/`, so it can't widen access to the sandbox resources |
| `trustee_policy_validate_e2e` | `false` | `validate trustee_policy` also starts two confidential pods (one approved, one with a changed initdata) |

After changing a setting, re-run `install trustee`: it restarts each Trustee service whose configuration changed (Kubernetes doesn't restart pods for a changed ConfigMap on its own).

## Certificates and the initdata digest

- **The TDs pin the CA**, not the serving certificate: `confidential_containers` puts the CA from the TLS
  Secret's `ca.crt` into the initdata. A renewed serving certificate (signed by the same CA) changes nothing.
- **The KBS doesn't reload its certificate:** after cert-manager renews it, re-run `install trustee`, which
  restarts the KBS when it serves an older certificate than the Secret's. `validate trustee` fails in that
  case and warns 30 days before expiry. The default lifetime is one year.
- **A new CA** (e.g. after `trustee_teardown_delete_data`) changes the initdata digest: re-run
  `confidential_containers`, then `trustee_policy`, and restart running confidential pods.

## TDX reference values

Trustee's TDX rules compare each TD's measurements with reference values held by its **RVPS** (reference value
provider service). Without them no TDX TD is affirming.

| Name | What | Depends on |
|---|---|---|
| `mr_td` | the TD firmware (TDVF) | Kata version |
| `rtmr_1`, `tdvfkernel` | the guest kernel | Kata version |
| `rtmr_2`, `tdvfkernelparams` | the kernel command line | Kata version, the guest image's dm-verity hash, **this installation's proxy settings** (`agent.https_proxy`, `agent.no_proxy`) |
| `xfam` | the TD's CPU features | CPU generation (`trustee_tdx_xfam`) |

With `trustee_reference_values: auto`, `install trustee_policy`:
1. starts a short-lived reference TD (namespace `trustee-reference-values`, not opted in to the contract) on a
   TDX node
2. reads the firmware, kernel and command line from its QEMU process and computes the values
   (`roles/trustee_policy/files/kata_tdx_refvals.py`; Kata's TDs boot directly, without an initrd)
3. deletes the TD and registers the values in RVPS through the KBS admin API (`kbs-client config
   set-reference-value --type sample`)

Re-run `install trustee_policy` after changing Kata, the proxy settings or the guest image: the values follow
the new TDs. RVPS drops values **12 months** after registration; install re-registers them after
`trustee_reference_values_refresh_days`, and `validate trustee_policy` warns before they expire.

The values describe what the nodes ran at install time, so they are only as trustworthy as the nodes were
then. For production, compute them from the release artifacts on a machine you trust and register them on an
external KBS (below).

## External KBS (production)

Leave `trustee_enabled: false` and point the contract at your KBS:

```yaml
kbs_address: "https://kbs.example.com:8080"     # shared by every confidential workload
cc_kbs_cert: |                                   # the CA that signs the KBS's certificate
  -----BEGIN CERTIFICATE-----
  ...
```

The KBS owner loads the policies. Take them from `roles/trustee_policy/templates/`, with the approved digest
from the contract (`kubectl -n kube-system get cm confidential-runtime -o jsonpath='{.data.initdataDigest}'`).
The KBS owner also registers the [TDX reference values](#tdx-reference-values): run
`roles/trustee_policy/files/kata_tdx_refvals.py <sandbox id>` as root on a node with a running TD (the sandbox
ID comes from `crictl pods`), then `kbs-client config set-reference-value --type sample --provenance-file
<file>` with a JSON object of the values (`mr_td`, `rtmr_1`, `rtmr_2`, `xfam` as lists; `tdvfkernel`,
`tdvfkernelparams` as strings).
The TD reaches the KBS through the Kata agent's proxy settings: put the KBS host in `no_proxy` if the proxy
can't reach it. Expose only the KBS: Trustee's attestation service and RVPS check no callers (anyone who reaches
them can change the attestation policy or the reference values), so firewall them as this component does in the
cluster.

## Verify

`validate trustee`:
- the serving certificate is signed by the pinned CA and names the KBS service
- a probe pod gets a token over HTTPS with the CA, is refused without it, and the admin API needs the token
- the attestation service and the RVPS don't answer that probe pod: they accept only the KBS (and the RVPS also
  the attestation service)

`validate trustee_policy`:
- the loaded policies match the contract's current initdata
- RVPS still holds every registered reference value, and they are less than a year old (warns after
  `trustee_reference_values_warn_days`)
- with `trustee_policy_validate_e2e`: the approved TD fetches the probe resource, and a TD with a changed
  initdata is refused

## Limits

- **Real TDX evidence needs Intel's quote generation service** (QGS, part of Intel DCAP) and SGX on the TDX
  hosts: the `tdx_qgs` component installs them ([Intel® TDX Quote Service (DCAP)](tdx-qgs.md)). Without it a TD
  can't produce a quote.
- On coco-dev (no TEE) the initdata digest the KBS sees is the one the TD **reports**, not one the hardware
  vouches for. The flow works, but it proves nothing against a hostile host. On TDX the digest comes from the
  hardware quote (MRCONFIGID).
- The reference values come from the sample extractor, which takes unsigned values from the KBS admin. RVPS's
  signed formats (CoRIM, in-toto) aren't used yet.
- `rtmr_0` (the TD's firmware configuration and ACPI tables, provided by the host) isn't checked: Trustee's
  default policy doesn't use it.
- **Availability:** with the contract's attestation at start, the KBS, the attestation service, the nodes' quote
  service and Intel's collateral service (through the proxy) are on every confidential pod's start path. While one
  of them is unavailable, no new confidential pod starts (running ones keep running).
- **NetworkPolicies:** `install trustee` limits the attestation service (port 50004) to the KBS and the RVPS
  (50003) to the KBS and the attestation service, because neither checks its callers. A CNI that doesn't enforce
  NetworkPolicy leaves them open to every pod; `validate trustee` then fails.
- One policy serves every client of this KBS: Trustee 0.23.0 clients can select a policy, but this KBS maps
  no selectors, so every client gets the default policy.
- **Not backed up:** the installer's layer backups don't include Trustee's data PVCs (the KBS secrets and
  policies). Back up the `trustee` namespace's PVCs and the CA secret yourself, or keep the secrets' source of
  truth outside the cluster.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `install confidential_containers` fails "Trustee KBS certificate secret wasn't found" | Install `trustee` first |
| `validate trustee_policy` fails "policies were loaded for initdata …" | The initdata changed, or the KBS data volume was replaced: `install trustee_policy` |
| `validate trustee` fails "still serves the previous" certificate | The certificate was renewed: `install trustee` (restarts the KBS) |
| `validate confidential_containers` fails "doesn't pin the KBS's current CA" | Trustee has a new CA (e.g. after `trustee_teardown_delete_data`): `install confidential_containers`, then `trustee_policy`, and restart the confidential pods |
| A confidential pod never gets its resource; KBS log shows `403` | The TD's initdata isn't approved (stale policies), or no TEE without `trustee_allow_sample` |
| A TDX TD is refused although its initdata is approved; with `trustee_log_level: debug` the AS shows `"tcb_status":"OutOfDate"` | The platform's BIOS / microcode / TDX module is behind Intel's latest TCB recovery: update it, or set `trustee_tdx_min_tcb_date` to the platform's `tcb_date` |
| A TDX TD is refused after a Kata upgrade or a proxy change | The reference values describe the old TDs: `install trustee_policy` |
| `validate trustee_policy` fails "RVPS doesn't hold the registered reference value" | The RVPS volume was lost or replaced: `install trustee_policy` |
| `install trustee_policy` fails "matches no inventory host" | The TDX node's name isn't an inventory host: align the names, or `trustee_reference_values: none` and register the values yourself |
| KBS log shows no `POST /kbs/v0/attest` from the TD | TLS failed (the TD pins another CA), or the TD can't reach the KBS (network policy, proxy) |
| `trustee_policy` refuses `trustee_allow_sample` | A node can run TDX guests: development mode would expose the resources. Use real TDX, or `trustee_allow_sample_force` |
