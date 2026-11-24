# Intel® TDX Quote Service (DCAP) — Quick Guide

[← Docs Index](../README.md)

For [Trustee](trustee.md) to verify a Trust Domain, the TD must present a **quote**: its measurements, signed
on the node by Intel's Quoting Enclave with a key that an Intel certificate (the **PCK certificate**) vouches
for. The optional platform component `tdx_qgs` installs what makes quotes on each TDX node, using Intel's chart
[`intel-tdx-qgs`](https://github.com/intel/confidential-computing.tee.dcap.k8s.qgs):

| Part | What |
|---|---|
| Intel SGX device plugin | Gives the quote service the SGX devices (`sgx.intel.com/enclave`, `sgx.intel.com/provision`) |
| Quote Generation Service (QGS) | One pod per node, listening on the host socket `/var/run/tdx-qgs/qgs.socket`. Kata's QEMU passes a TD's quote request to it; Kata uses this socket by itself when it exists at TD start |
| Registration (Online mode) | Reads the platform manifest the BIOS provides and sends it to **Intel PCS** (`api.trustedservices.intel.com`, through `https_proxy`), which returns the node's PCK certificate. It is stored in a Secret; no PCCS is needed |

> [!NOTE]
> Off by default (`tdx_qgs_enabled: false`). Needs bare-metal nodes with **TDX and SGX on in the BIOS** and Node
> Feature Discovery (its label `feature.node.kubernetes.io/cpu-security.sgx.enabled=true` places the pods).
> Not on OpenShift.

## Enable

In `global_config.yaml`:

```yaml
tdx_qgs_enabled: true
```

Install it before the TDs that should attest start: a TD started earlier keeps its old quote path until it is
restarted. Warm pools replace their TDs when the confidential-runtime contract changes; restart other TDX pods.

## What it installs

| Resource | Namespace |
|---|---|
| Namespace `intel-dcap-operator-system`, Pod Security `privileged` (warn/audit `restricted`): the pods use the SGX devices, a host folder for the socket and the EFI variables | — |
| Helm release `intel-tdx-dcap` (chart `oci://ghcr.io/intel/intel-tdx-qgs` 0.27.0, images pinned by digest): SGX device plugin DaemonSet, QGS DaemonSet, registrar Deployment (Online mode) | `intel-dcap-operator-system` |
| Per node: a platform-data Secret (`type=platform-data`) and its PCK certificate (`<name>-pck`, label `fmspc`) | `intel-dcap-operator-system` |

## Settings

| Setting | Default | What |
|---|---|---|
| `tdx_qgs_mode` | `Online` | `Online`: register with Intel PCS. `Offline` / `External`: certificates provided another way (see the chart's README) |
| `tdx_qgs_node_selector` | NFD's SGX label | Nodes that run the quote service |
| `tdx_qgs_sgx_plugin_enabled` | `true` | `false` when the cluster already runs the Intel SGX device plugin |
| `tdx_qgs_pcs_api_key_secret` | `intel-pcs-api-key` | Optional Intel PCS API key: create the Secret yourself (key `api-key`) in the namespace. Without one, requests share Intel's anonymous rate limit |
| `tdx_qgs_cert_wait_seconds` | `180` | How long install waits for every node's PCK certificate |
| `tdx_qgs_chart_version` | `0.27.0` | Chart version |

## Verify

```bash
./toolkit_manager.sh validate tdx_qgs --only
kubectl -n intel-dcap-operator-system get pods,secrets
ls -l /var/run/tdx-qgs/qgs.socket          # on a TDX node
```

`validate` checks, on every SGX node: the SGX resources, the PCK certificate, and a Ready QGS pod (its probe
checks the socket).

## Security notes

- The pods share a ServiceAccount that can read every Secret in their namespace, including the PCS API key:
  keep other Secrets and workloads out of it, and limit who can edit it.
- Registration sends each platform's manifest and IDs to Intel PCS.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Install fails: `Intel PCS answered: Error-Code: PackageNotFound` | Intel's production PCS doesn't recognise the CPUs. **Pre-production (sample) CPUs are known only to Intel's sandbox PCS**, and the chart's registrar uses the production service. Use a platform with production CPUs, or provide the certificate yourself (`tdx_qgs_mode: External`) |
| Install fails: no PCS answer in the registrar log | The registrar can't reach `api.trustedservices.intel.com`. Check `https_proxy`. A `no_proxy` entry such as `.intel.com` sends it direct |
| "no node matches" | SGX is off in the BIOS, or NFD isn't running: `kubectl get nodes -L feature.node.kubernetes.io/cpu-security.sgx.enabled` |
| QGS pod stuck in `Init` | It waits for the PCK certificate Secret: see the registrar's log |
| A TD's attestation fails, QGS is fine | The TD started before the quote service: restart it. On the host, its QEMU command line shows `quote-generation-socket` with `unix` and the socket path once it uses QGS |

## Cleanup

```bash
./toolkit_manager.sh teardown tdx_qgs --only
```

Uninstalls the chart and deletes the namespace with the platform data and certificates (a reinstall registers
again). If you created the PCS API key Secret, the namespace is kept for it (the platform data, the certificates
and the registrar's `piid-index` are still removed). Running TDs keep running but can't get new quotes, and with the
contract's attestation at start (`confidential_containers` with a KBS) no new confidential pod starts until the
quote service is back. The empty host folder `/var/run/tdx-qgs` stays until the next reboot.
