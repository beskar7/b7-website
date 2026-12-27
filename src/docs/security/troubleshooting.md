# Security Troubleshooting

Symptom, cause, fix. For other problems see [Troubleshooting](../troubleshooting.md).

## BMC TLS and credentials

| Symptom | Cause | Fix |
|---|---|---|
| `RedfishConnectionReady=False (CABundleFetchFailed)` | The Secret named by `caBundleSecretRef` is missing, or has neither `ca.crt` nor `tls.crt`, or both are empty. | Create the Secret in the host's namespace with a PEM `ca.crt`. |
| `CredentialsNotAuthorized` on a host with `caBundleSecretRef` | The credentials Secret does not name the CA Secret in its `bmc-ca-secret` annotation. | Check the host's `caBundleSecretRef` is the CA your BMCs present, then set the annotation (below). |
| `CredentialsNotAuthorized` | The Secret's `bmc-addresses` does not list the host's `address`, or the annotation is missing or malformed. | Check the address really is this host's BMC, since someone may have re-pointed it. Then add it to the annotation. Add `bmc-insecure-transport: "true"` for `http://` or `insecureSkipVerify: true`. Full steps: [Troubleshooting → 17](../troubleshooting.md#physicalhost-reports-credentialsnotauthorized). |
| `InsecureCABundleConflict` | The spec sets both `insecureSkipVerify: true` and `caBundleSecretRef`. | Remove one (below). |
| `MissingCredentials` | The credentials Secret lacks `username` or `password`. | Add the keys. If both exist and the BMC still rejects them, test with `curl` (below). |
| `RedfishConnectionFailed` or `RedfishQueryFailed` with "refused a request to ... it is not the BMC's address" | The BMC redirected, or linked, to another scheme, host or port than `address`. | If it only moves `http://` to `https://` or to another port, set `address` to the origin that serves Redfish. A redirect to another host is a misconfigured BMC or something on the path. Find out which before you change anything. |
| Certificate validation fails for a public-CA BMC | The chain is incomplete or the name does not match. | Check with `openssl s_client -connect bmc.example.com:443 -showcerts -verify_return_error </dev/null`. An internal CA needs `caBundleSecretRef`. |

Set the CA annotation:

```bash
kubectl annotate secret <credentials-secret> -n <namespace> --overwrite \
  beskar7.infrastructure.cluster.x-k8s.io/bmc-ca-secret=<ca-secret>
```

Resolve `InsecureCABundleConflict`:

```bash
kubectl patch physicalhost <name> --type=json \
  -p='[{"op":"remove","path":"/spec/redfishConnection/caBundleSecretRef"}]'
# or
kubectl patch physicalhost <name> --type=merge \
  -p='{"spec":{"redfishConnection":{"insecureSkipVerify":false}}}'
```

Test credentials by hand:

```bash
USER=$(kubectl get secret <secret> -n <ns> -o jsonpath='{.data.username}' | base64 -d)
PASS=$(kubectl get secret <secret> -n <ns> -o jsonpath='{.data.password}' | base64 -d)
curl -sk -u "$USER:$PASS" https://<bmc-address>/redfish/v1/Systems
```

If `curl` works, the credentials are fine. Look at the BMC's firewall, user and role.

## `401 Unauthorized` from `:8082`

Every authentication failure returns an opaque `401`. The manager logs the reason at default verbosity, never the token:

```bash
kubectl logs -n capb7-system deployment/capb7-controller-manager -f | grep "rejected bearer token"
```

| `reason` | Cause | Fix |
|---|---|---|
| `get PhysicalHost: ... not found` | The URL names a host that does not exist. | Check the namespace and host name in the iPXE command line. |
| `host ... has no valid Beskar7Machine consumer` | The host is not claimed. | Expected after the `Beskar7Machine` was deleted. Otherwise check `spec.consumerRef`. |
| `get bootstrap-token Secret ...` | `<host>-bootstrap-token` is missing. | The machine controller has not minted credentials yet, or the Secret was deleted. Check the `Beskar7Machine` status. |
| `bootstrap-token Secret ... is not bound to the host's current consumer` | The token was minted for a different `Beskar7Machine` than the one the host is claimed by now. | A new claim mints fresh credentials. Re-PXE the host. A `Ready` host needs nothing, since no callback follows `Ready`. A run caught mid-flight ends in `InspectionTimedOut` or `DeploymentTimedOut`. |
| `no bootstrap token issued for host ...` | The Secret has no `plaintext-token`. | As for a missing Secret. |
| `bootstrap token for host ... has no valid expiry` | `token-expires-at` is missing or unparseable. | Don't edit the Secret. Re-claim the host, or delete the Secret while the host is `InUse`. |
| `bootstrap token expired for host ...` | Past its lifetime (60 minutes by default). | Delete `<host>-bootstrap-token` so the controller mints a new one, then re-PXE the host. |
| `the run of host ... is over` | The host is `Ready`, or its machine has failed terminally, and an inspector still asked for `/bootstrap` or `/network-data` or sent its inspection report. | Expected: a finished run cannot read the bootstrap data. Replace a failed machine by deleting its `Machine`. |
| `host is not in a cleaning run` or `... holds no cleaning credentials` | A `/cleaned` or `/clean-failed` report arrived outside a cleaning run, or after its 30-minute token expired. | Check `status.state` is `Cleaning` and the `HostCleaned` condition. See [PhysicalHost](../physicalhost.md). |
| `bootstrap token mismatch for host ...` | The token on the wire does not hash to the one in the Secret. | The iPXE command line is stale. Re-PXE the host. If it keeps happening, your iPXE template is truncating or escaping the token. |

## RBAC

**The manager logs `forbidden`.** Find the denied verb and resource, then compare with what the ServiceAccount has:

```bash
kubectl logs -n capb7-system deployment/capb7-controller-manager | grep -i forbidden
kubectl auth can-i --list --as=system:serviceaccount:capb7-system:capb7-manager
```

If the resource is one beskar7 should need, such as `beskar7machines/finalizers`, the shipped role is incomplete. File a bug. Don't grant anything beskar7 shouldn't need.

**Scraping `/metrics` returns 401 or 403.** The scraper's ServiceAccount needs `capb7-metrics-reader`:

```bash
kubectl create clusterrolebinding prometheus-metrics-reader \
  --clusterrole=capb7-metrics-reader \
  --serviceaccount=monitoring:prometheus
```

For local development, set `--secure-metrics=false` and use plain HTTP.

## Webhook

**`failed calling webhook "validation.beskar7cluster..."`.** The only webhooks are the `Beskar7Cluster` validating and defaulting webhooks. Check them:

```bash
kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations -l app.kubernetes.io/name=beskar7
kubectl get certificate -n capb7-system
kubectl get pods -n capb7-system
```

Usual causes:

- cert-manager is missing or its `Certificate` is not `Ready`. The webhook server fails the TLS handshake. Install it and wait.
- `webhook.enabled=false`, but a `ValidatingWebhookConfiguration` is still applied. Delete it or re-enable the webhook.
- The webhook server is not running. Look for certificate load errors in the manager log.

**A webhook error for `PhysicalHost`, `Beskar7Machine` or `Beskar7MachineTemplate`.** None of these has a webhook. The error comes from a leftover configuration from an older install. Find and delete it:

```bash
kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations | grep beskar7
```

## Network and pod security

**Booted hosts time out on `:8082`.** Bare-metal hosts are usually outside the Pod CIDR. The chart's NetworkPolicy allows `:8082` from anywhere. If another policy in your cluster blocks it, change that one. `/healthz` needs no authentication, so use it to separate a network fault from an auth fault:

```bash
kubectl run -it --rm debug --image=curlimages/curl --restart=Never -- \
  curl -kv https://capb7-controller-manager.capb7-system.svc.cluster.local:8082/healthz
```

**The pod fails to start with a security-context error.** Under a Pod Security Admission profile, compare the pod with the chart's Deployment, which fits `restricted`. If you customised the manifest, restore the field you removed.

```bash
kubectl get pod -n capb7-system -l app.kubernetes.io/name=beskar7 -o yaml | grep -A20 securityContext
```

## Diagnostic bundle

For an issue report:

```bash
kubectl get pods -n capb7-system -o yaml > pods.yaml
kubectl get clusterrole -l app.kubernetes.io/name=beskar7 -o yaml > clusterrole.yaml
kubectl get networkpolicy -n capb7-system -o yaml > networkpolicy.yaml
kubectl get physicalhost -o yaml > physicalhosts.yaml
kubectl logs -n capb7-system deployment/capb7-controller-manager --tail=500 > controller.log
```

Redact BMC addresses if you share it. Never include the credentials Secret or any `<host>-bootstrap-token` Secret.

## See also

- [Security](index.md)
- [Configuration](configuration.md)
- [RBAC hardening](rbac-hardening.md)
