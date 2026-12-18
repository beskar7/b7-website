# Cluster templates

From v0.16.0, each release ships templates for `clusterctl generate cluster`. They render a whole workload cluster on [Kairos](https://kairos.io/) with k0s or k3s: a control plane, a worker pool and the beskar7 objects for both.

| Flavor | Distribution | What it renders |
|---|---|---|
| `kairos-k0s` | k0s | All objects of one cluster. |
| `kairos-k3s` | k3s | All objects of one cluster. |
| `kairos-k0s-clusterclass` | k0s | A `Cluster` that uses the ClusterClass `beskar7-kairos-k0s`. |
| `kairos-k3s-clusterclass` | k3s | A `Cluster` that uses the ClusterClass `beskar7-kairos-k3s`. |

`--flavor` is required, because there is no default template. There is no kubeadm template either. For kubeadm on a cloud image, start from [Beskar7Machine → Cloud images](beskar7machine.md#cloud-images-targetimagelayout-generic).

## Before you start

1. **Install beskar7 with clusterctl**, with `BESKAR7_BOOTSTRAP_URL_BASE` set to an address the hosts can reach. See [Installation](installation.md#install).
2. **Install cluster-api-provider-kairos (CAPK)**, the bootstrap and control-plane provider. You need v0.3.1 or later, and v0.3.2 or later for the ClusterClasses. clusterctl v1.15 and later know it. For older versions, add it to `~/.cluster-api/clusterctl.yaml`:

    ```yaml
    providers:
      - name: kairos-io
        type: BootstrapProvider
        url: https://github.com/kairos-io/cluster-api-provider-kairos/releases/latest/bootstrap-components.yaml
      - name: kairos-io
        type: ControlPlaneProvider
        url: https://github.com/kairos-io/cluster-api-provider-kairos/releases/latest/control-plane-components.yaml
    ```

    ```bash
    clusterctl init --bootstrap kairos-io --control-plane kairos-io
    ```

3. **Give CAPK a management API address the hosts can reach.** Control-plane nodes send their kubeconfig back to the management cluster. By default they get its in-cluster address, which bare metal cannot reach, and the `KairosControlPlane` waits on `KubeconfigReady` forever. Set this after `clusterctl init` and again after every `clusterctl upgrade`:

    ```bash
    kubectl -n capi-kairos-bootstrap-system set env \
      deployment/capi-kairos-bootstrap-controller-manager \
      KAIROS_MANAGEMENT_API_OVERRIDE=https://<management-api-address>:6443
    ```

4. **Build a Kairos image with the beskar7 stages** and serve it. It needs the provider ID stage and, for k0s, the start gate. See [Building a target image](building-images.md#add-the-beskar7-stages-to-cos_oem).
5. **Label your hosts.** The templates claim `PhysicalHost`s in the cluster's namespace labelled `node-role: control-plane` or `node-role: worker`. With no match, machines wait with `NoMatchingPhysicalHost`.
6. **Create the namespace.** The templates do not create it.
7. **For the `-clusterclass` flavors, turn on Cluster API's topology controller**, which is off by default. Install Cluster API with `CLUSTER_TOPOLOGY=true clusterctl init`, or set `--feature-gates=ClusterTopology=true` on `capi-controller-manager`. Without it the `Cluster` is accepted and never reconciled.

## Generate and apply

```bash
export CONTROL_PLANE_ENDPOINT_HOST=192.0.2.50
export CONTROL_PLANE_VIP_INTERFACE=enp1s0
export INSPECTION_IMAGE_URL=https://boot-server.example.com/inspector
export TARGET_IMAGE_URL=http://192.0.2.1:8090/kairos-k0s.raw
export TARGET_IMAGE_DIGEST=sha256:<hex>
export KAIROS_SSH_PUBLIC_KEY="$(cat ~/.ssh/id_ed25519.pub)"

kubectl create namespace demo
clusterctl generate cluster demo --infrastructure beskar7 --flavor kairos-k0s \
  --target-namespace demo \
  --kubernetes-version v1.34.8+k0s \
  --control-plane-machine-count 3 --worker-machine-count 2 \
  > demo.yaml
kubectl apply -f demo.yaml
```

The control plane comes up first. The workers wait until you create the [worker join token](#worker-join-token).

## Variables

| Variable | Default | Meaning |
|---|---|---|
| `CONTROL_PLANE_ENDPOINT_HOST` | required | Address of the Kubernetes API. See below. |
| `CONTROL_PLANE_ENDPOINT_PORT` | `6443` | Port of the Kubernetes API. |
| `CONTROL_PLANE_VIP_INTERFACE` | required | Interface kube-vip announces the address on, the same on every control-plane host. Ignored with one replica, but still required. |
| `INSPECTION_IMAGE_URL` | required | Base URL of the inspector files (`vmlinuz` and `initrd.img`). |
| `TARGET_IMAGE_URL` | required | URL of the Kairos raw image. |
| `TARGET_IMAGE_DIGEST` | required | `sha256:<hex>` digest of that image. |
| `KAIROS_SSH_PUBLIC_KEY` | required | SSH public key for the `kairos` user. |

clusterctl fills in the rest from its command line: the cluster name, namespace, Kubernetes version and machine counts. Use 1, 3 or 5 control planes. Add `--list-variables` to print a template's variables.

### Control-plane endpoint

beskar7 does not create a load balancer, so you choose the address:

- **3 or 5 control planes:** a free address on the hosts' network segment. kube-vip claims it by ARP. The workers and the management cluster must reach it.
- **1 control plane:** the reserved address of that host. `kubectl apply` then prints a CAPK warning that kube-vip is not rendered. That is expected.

### Kubernetes version

`--kubernetes-version` must be exactly what the image's kubelet reports, as in the `VERSION` column of `kubectl get nodes`. Nothing is installed from it, but Cluster API v1.14 and later compare the two as strings. On a mismatch, the `MachineDeployment` never reports its workers up to date, and a ClusterClass cluster refuses later version changes.

| Distribution | Release | Use |
|---|---|---|
| k0s | `v1.34.8+k0s.0` | `v1.34.8+k0s` |
| k3s | `v1.34.3+k3s3` | `v1.34.3+k3s3` |

## Worker join token

Workers join with a token from the running control plane. Once it is up, create the Secret `<cluster>-worker-token` with the key `token` in the cluster's namespace. The token must not end in a newline, or CAPK rejects it.

=== "k0s"

    ```bash
    ssh kairos@<control-plane-node> 'sudo k0s token create --role=worker' | tr -d '\n' > worker-token
    kubectl -n demo create secret generic demo-worker-token --from-file=token=worker-token
    rm -f worker-token
    ```

=== "k3s"

    ```bash
    ssh kairos@<control-plane-node> 'sudo cat /var/lib/rancher/k3s/server/node-token' | tr -d '\n' > worker-token
    kubectl -n demo create secret generic demo-worker-token --from-file=token=worker-token
    rm -f worker-token
    ```

## ClusterClass

With a `-clusterclass` flavor, clusterctl adds the ClusterClass and its templates to the output if the namespace does not have them yet. Every later cluster in that namespace uses the class already there.

Each `Cluster` sets its own values as class variables:

| Variable | Default | Meaning |
|---|---|---|
| `controlPlaneEndpoint` | required | `host` and `port` (default `6443`) of the Kubernetes API. |
| `controlPlaneVIPInterface` | none | Interface kube-vip uses. Needed with 3 or 5 control planes. |
| `image` | required | `url` and `digest` of the Kairos image, for control plane and workers. |
| `poolRef` | none | The [PhysicalHostPool](physicalhostpool.md) every machine claims from. |
| `controlPlaneHostSelector` | `node-role: control-plane` | Label selector for control-plane hosts. |
| `workerHostSelector` | `node-role: worker` | Label selector for worker hosts. A `MachineDeployment` can override it. |

A second cluster from the same class, on its own image and pool, with its workers on one rack:

```yaml
apiVersion: cluster.x-k8s.io/v1beta2
kind: Cluster
metadata:
  name: edge-02
  namespace: demo
spec:
  topology:
    classRef:
      name: beskar7-kairos-k0s
    version: v1.34.8+k0s
    controlPlane:
      replicas: 3
    workers:
      machineDeployments:
      - class: default-worker
        name: md-0
        replicas: 2
        variables:
          overrides:
          - name: workerHostSelector
            value:
              matchLabels:
                node-role: worker
                rack: b
    variables:
    - name: controlPlaneEndpoint
      value:
        host: 192.0.2.60
    - name: controlPlaneVIPInterface
      value: enp1s0
    - name: image
      value:
        url: http://192.0.2.1:8090/kairos-k0s-v2.raw
        digest: sha256:<hex>
    - name: poolRef
      value: rack-b
```

The inspector URL and SSH key belong to the class, so all its clusters share them. For different ones, create the class in another namespace.

### Changing a variable

Changing `image`, `poolRef` or a host selector on a `Cluster` does two different things:

- **Workers are replaced one at a time.** By default each replacement needs a free matching host before the old one is released.
- **Control-plane machines are not replaced.** CAPK replaces them only when the Kubernetes version changes, so only machines created later get the new value. A single-node control plane is never replaced.

To upgrade Kubernetes, change `spec.topology.version` together with an `image` whose kubelet reports that version.

## See also

- [Beskar7ClusterTemplate](beskar7clustertemplate.md), to write your own ClusterClass
- [Building a target image](building-images.md)
- [Troubleshooting](troubleshooting.md)
