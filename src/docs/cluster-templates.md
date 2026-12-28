# Cluster templates

From v0.16.0, each release ships templates for `clusterctl generate cluster`. They render a whole workload cluster: a control plane, a worker pool and the beskar7 objects for both. From v0.17.0 there is a default template for kubeadm on a cloud image. The others use [Kairos](https://kairos.io/) with k0s or k3s.

| Flavor | Distribution | What it renders |
|---|---|---|
| none (the default, from v0.17.0) | kubeadm on a cloud image | All objects of one cluster. |
| `clusterclass` (from v0.17.0) | kubeadm on a cloud image | A `Cluster` that uses the ClusterClass `beskar7`. |
| `kairos-k0s` | k0s | All objects of one cluster. |
| `kairos-k3s` | k3s | All objects of one cluster. |
| `kairos-k0s-clusterclass` | k0s | A `Cluster` that uses the ClusterClass `beskar7-kairos-k0s`. |
| `kairos-k3s-clusterclass` | k3s | A `Cluster` that uses the ClusterClass `beskar7-kairos-k3s`. |

`clusterctl generate cluster` without `--flavor` renders the kubeadm template: a `Cluster`, a `Beskar7Cluster`, a `KubeadmControlPlane` with its `Beskar7MachineTemplate`, and a worker `MachineDeployment` with its own `Beskar7MachineTemplate` and `KubeadmConfigTemplate`. The control plane runs kube-vip for the endpoint. With v0.16.0 and v0.16.1 `--flavor` is required, because those releases have no default template, and a Kairos flavor is all they ship.

The two kinds of template put the bootstrap data in different places, so each needs its own kind of image:

- **The kubeadm templates** use a cloud image with `targetImageLayout: Generic`. The inspector adds a cloud-init NoCloud config drive at the end of the target disk and writes the bootstrap data there ([inspector contract §9.5](inspector-contract.md#95-generic-layout-v5)). Cluster API's kubeadm bootstrap provider produces it, and `clusterctl init` installs that provider by default.
- **The Kairos templates** use Kairos, because the inspector writes the bootstrap data verbatim into the image's `COS_OEM` partition, so the bootstrap data must be a Kairos cloud-config. [cluster-api-provider-kairos](https://github.com/kairos-io/cluster-api-provider-kairos) (CAPK) produces it.

## Before you start

1. **Install beskar7 with clusterctl**, with `BESKAR7_BOOTSTRAP_URL_BASE` set to an address the hosts can reach. See [Installation](installation.md#install).
2. **For the kubeadm templates, prepare a kubeadm cloud image and an inspector at contract `v5` or later.** The image, served at `TARGET_IMAGE_URL`, must:

    - have kubeadm, the kubelet and containerd installed, at `KUBERNETES_VERSION`. The control plane pulls its images and kube-vip (`KUBE_VIP_IMAGE`) unless the image has them;
    - run cloud-init with `NoCloud` in its datasource list, so it reads the `CIDATA` config drive. Generic cloud images do, cloud-specific builds do not;
    - be a raw whole-disk image with a GPT partition table (an MBR one works only on disks up to 2 TiB).

    Kubernetes [image-builder](https://github.com/kubernetes-sigs/image-builder) builds one, for example with `make build-raw-ubuntu-2404-efi` in `images/capi`. The inspection image at `INSPECTION_IMAGE_URL` must implement contract `v5` or later, or the machines fail with `InspectorContractUnsupported`. See [Cloud images](beskar7machine.md#cloud-images-targetimagelayout-generic) for what the `Generic` layout needs.

    Each control-plane host needs a default route once it boots the image, because kubeadm takes the API server's address from it. On a host without one, `kubeadm init` stops with `no default routes found` and the Machine never gets a Node. Without network data, cloud-init configures DHCP on one NIC only. If that NIC's network has no gateway (a separate provisioning network, for example), give the host network data that brings up its routed NIC and the kube-vip interface (`CONTROL_PLANE_VIP_INTERFACE`): `spec.networkDataSecretRef` on the `PhysicalHost` ([API reference](api-reference.md#specnetworkdatasecretref)).

3. **For the Kairos templates, install cluster-api-provider-kairos (CAPK)**, the bootstrap and control-plane provider. You need v0.3.1 or later, and v0.3.2 or later for the Kairos ClusterClasses. clusterctl v1.15 and later know it. For older versions, add it to `~/.cluster-api/clusterctl.yaml`:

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

4. **For the Kairos templates, give CAPK a management API address the hosts can reach.** Control-plane nodes send their kubeconfig back to the management cluster. By default they get its in-cluster address, which bare metal cannot reach, and the `KairosControlPlane` waits on `KubeconfigReady` forever. Set this after `clusterctl init` and again after every `clusterctl upgrade`:

    ```bash
    kubectl -n capi-kairos-bootstrap-system set env \
      deployment/capi-kairos-bootstrap-controller-manager \
      KAIROS_MANAGEMENT_API_OVERRIDE=https://<management-api-address>:6443
    ```

5. **For the Kairos templates, build a Kairos image with the beskar7 stages** and serve it. It needs the provider ID stage and, for k0s, the start gate. See [Building a target image](building-images.md#add-the-beskar7-stages-to-cos_oem).
6. **Label your hosts.** The templates claim `PhysicalHost`s in the cluster's namespace labelled `node-role: control-plane` or `node-role: worker`. With no match, machines wait with `NoMatchingPhysicalHost`.
7. **Create the namespace.** The templates do not create it.
8. **For the ClusterClass flavors, turn on Cluster API's topology controller**, which is off by default. Install Cluster API with `CLUSTER_TOPOLOGY=true clusterctl init`, or set `--feature-gates=ClusterTopology=true` on `capi-controller-manager`. Without it the `Cluster` is accepted and never reconciled.

## Generate and apply

The default template, a kubeadm cluster (from v0.17.0; with v0.16.0 or v0.16.1 use a Kairos flavor below):

```bash
export CONTROL_PLANE_ENDPOINT_HOST=192.0.2.50
export CONTROL_PLANE_VIP_INTERFACE=enp1s0
export INSPECTION_IMAGE_URL=https://boot-server.example.com/inspector
export TARGET_IMAGE_URL=http://192.0.2.1:8090/ubuntu-2404-kube-v1.34.3.raw
export TARGET_IMAGE_DIGEST=sha256:<hex>
export SSH_PUBLIC_KEY="$(cat ~/.ssh/id_ed25519.pub)"

kubectl create namespace demo
clusterctl generate cluster demo --infrastructure beskar7 \
  --target-namespace demo \
  --kubernetes-version v1.34.3 \
  --control-plane-machine-count 3 --worker-machine-count 2 \
  > demo.yaml
kubectl apply -f demo.yaml
```

Then install a pod network ([kubeadm: the pod network](#kubeadm-the-pod-network)). A Kairos cluster on k0s:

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

The control plane comes up first. The workers wait until you create the [worker join token](#worker-join-token). The kubeadm templates need no token.

For a kubeadm cluster from the ClusterClass use `--flavor clusterclass`. For k3s use `--flavor kairos-k3s` and a k3s `--kubernetes-version`. For a Kairos cluster from a ClusterClass use `--flavor kairos-k0s-clusterclass` or `--flavor kairos-k3s-clusterclass`. `clusterctl generate cluster demo --infrastructure beskar7 --flavor <flavor> --list-variables` prints the variables of a template.

## kubeadm: the pod network

A kubeadm cluster has no pod network until you install one: its Nodes stay `NotReady` and CoreDNS stays `Pending`. Install a CNI (Calico or Cilium, for example) once the first control-plane Machine is running, configured for `POD_CIDR`:

```bash
clusterctl get kubeconfig demo -n demo > demo.kubeconfig
kubectl --kubeconfig demo.kubeconfig apply -f <your CNI's manifest>
```

The Kairos images bring their distribution's own pod network.

## Variables

The Templates column says which templates use a variable: `all`, the `kubeadm` ones (the default and `clusterclass`), or the `Kairos` ones.

| Variable | Default | Templates | Meaning |
|---|---|---|---|
| `CONTROL_PLANE_ENDPOINT_HOST` | required | all | Address of the Kubernetes API. See below. |
| `CONTROL_PLANE_ENDPOINT_PORT` | `6443` | all | Port of the Kubernetes API. |
| `CONTROL_PLANE_VIP_INTERFACE` | required | all | Interface kube-vip announces the address on, the same on every control-plane host. The Kairos templates ignore it with one replica, but still require it. |
| `INSPECTION_IMAGE_URL` | required | all | Base URL of the inspector files (`vmlinuz` and `initrd.img`). |
| `TARGET_IMAGE_URL` | required | all | URL of the raw image: a kubeadm cloud image or a Kairos image. |
| `TARGET_IMAGE_DIGEST` | required | all | `sha256:<hex>` digest of that image. |
| `SSH_PUBLIC_KEY` | required | kubeadm | SSH public key for the `capb7` user, which has passwordless sudo. |
| `POD_CIDR` | `10.244.0.0/16` | kubeadm | Pod network. It must not overlap the hosts' network or `SERVICE_CIDR`. |
| `SERVICE_CIDR` | `10.96.0.0/12` | kubeadm | Service network. |
| `KUBE_VIP_IMAGE` | `ghcr.io/kube-vip/kube-vip:v1.3.2` | kubeadm | kube-vip image the control-plane nodes run, for a mirror or another version. |
| `KAIROS_SSH_PUBLIC_KEY` | required | Kairos | SSH public key for the `kairos` user. |

clusterctl fills in the rest from its command line: the cluster name, namespace, Kubernetes version and machine counts. Use 1, 3 or 5 control planes. With the kubeadm templates the cluster name must have no dots, so that every Machine name is a single DNS label ([Cloud images](beskar7machine.md#cloud-images-targetimagelayout-generic)). Add `--list-variables` to print a template's variables.

### Control-plane endpoint

beskar7 does not create a load balancer, so you choose the address:

- **The kubeadm templates:** a free address on the hosts' network segment, with any number of control planes. kube-vip runs on every control-plane node and claims it by ARP. The workers and the management cluster must reach it.
- **The Kairos templates, 3 or 5 control planes:** a free address, as for kubeadm.
- **The Kairos templates, 1 control plane:** the reserved address of that host. `kubectl apply` then prints a CAPK warning that kube-vip is not rendered. That is expected.

### Kubernetes version

`--kubernetes-version` must be exactly what the image's kubelet reports, as in the `VERSION` column of `kubectl get nodes`. The kubelet comes with the image, not from this value, and Cluster API v1.14 and later compare the two as strings. On a mismatch, the `MachineDeployment` never reports its workers up to date, and a ClusterClass cluster refuses later version changes.

| Distribution | Release | Use |
|---|---|---|
| kubeadm | the upstream version the image was built with, `v1.34.3` for example | `v1.34.3` |
| k0s | `v1.34.8+k0s.0` | `v1.34.8+k0s` |
| k3s | `v1.34.3+k3s3` | `v1.34.3+k3s3` |

With kubeadm the version also sets the version of the control-plane components kubeadm deploys.

## Worker join token

The kubeadm templates need none: the kubeadm bootstrap provider creates the workers' join tokens. Kairos workers join with a token from the running control plane. Once it is up, create the Secret `<cluster>-worker-token` with the key `token` in the cluster's namespace. The token must not end in a newline, or CAPK rejects it.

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

With a ClusterClass flavor, clusterctl adds the ClusterClass and its templates to the output if the namespace does not have them yet. The classes are `beskar7` (kubeadm, from v0.17.0), `beskar7-kairos-k0s` and `beskar7-kairos-k3s`. Every later cluster in that namespace uses the class already there.

`beskar7` generates what the default template renders, and a test keeps the two in step. The `clusterclass` flavor sets the pod and service networks on the `Cluster` (`spec.clusterNetwork`) from `POD_CIDR` and `SERVICE_CIDR`.

Each `Cluster` sets its own values as class variables:

| Variable | Default | Meaning |
|---|---|---|
| `controlPlaneEndpoint` | required | `host` and `port` (default `6443`) of the Kubernetes API. It cannot be changed, see [Changing a variable](#changing-a-variable). |
| `controlPlaneVIPInterface` | required for `beskar7`; for the Kairos classes, none | Interface kube-vip uses. The Kairos classes need it with 3 or 5 control planes. |
| `image` | required | `url` and `digest` of the raw image, for control plane and workers: a kubeadm cloud image for `beskar7`, a Kairos image for the Kairos classes. |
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

The inspector URL and SSH key belong to the class, so all its clusters share them (`SSH_PUBLIC_KEY` for `beskar7`, `KAIROS_SSH_PUBLIC_KEY` for the Kairos classes). `beskar7` also takes `KUBE_VIP_IMAGE`, so all its clusters run the same kube-vip. For different ones, create the class in another namespace.

### Changing a variable

`controlPlaneEndpoint` cannot be changed. Cluster API rejects the update with `controlPlaneEndpoint is immutable`. Cluster API copies the endpoint into the `Cluster` only while the `Cluster` has none, so a new endpoint would move kube-vip and the `Beskar7Cluster`, and with the Kairos classes the workers' `serverAddress`, but leave the `Cluster` and its kubeconfig on the old address. With `beskar7` it would also leave the API server certificates on the old one. For another endpoint, create another cluster. The Kairos classes got this rule in v0.16.1. A class you applied from the v0.16.0 release does not have it: apply the class from a later release again.

The rule does not cover overrides. Do not set a `controlPlaneEndpoint` override on the control plane or on a `MachineDeployment`: adding or removing one is accepted and moves kube-vip anyway.

Changing `image`, `poolRef` or a host selector on a `Cluster` makes Cluster API generate new machine templates for it. What that rolls out:

- **Workers are replaced one at a time.** By default each replacement needs a free matching host before the old one is released.
- **kubeadm control-plane machines** (`beskar7`) are replaced one at a time, the usual `KubeadmControlPlane` rollout. Each replacement first needs a free host that matches the new template, with a single control plane too.
- **Kairos control-plane machines are not replaced.** CAPK replaces them only when the Kubernetes version changes, so only machines created later get the new value. A single-node control plane is never replaced.

With `beskar7`, a `controlPlaneVIPInterface` change rolls the control plane the same way, though no machine template changes: the interface is in kube-vip's manifest in the `KubeadmControlPlane`'s `kubeadmConfigSpec`. The workers are not replaced.

To upgrade Kubernetes, change `spec.topology.version` together with an `image` whose kubelet reports that version.

## See also

- [Beskar7ClusterTemplate](beskar7clustertemplate.md), to write your own ClusterClass
- [Building a target image](building-images.md)
- [Troubleshooting](troubleshooting.md)
