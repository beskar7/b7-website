# Concepts

beskar7 lets Cluster API create Kubernetes nodes on bare-metal servers. You register each server once, with its BMC address. When Cluster API asks for a machine, beskar7 picks a free server, boots it from the network, checks its hardware and writes your OS image to its disk.

## The resources

| Kind | What it is | Who creates it |
|---|---|---|
| `PhysicalHost` | One server: its BMC address, credentials and the hardware it reported. | You, once per server |
| `Beskar7Machine` | One node. Claims a `PhysicalHost` and provisions it. | Cluster API, from a template |
| `Beskar7MachineTemplate` | The machine spec that control planes and `MachineDeployment`s copy. | You |
| `Beskar7Cluster` | The cluster's control-plane endpoint and failure domains. | You, or Cluster API from a template |
| `Beskar7ClusterTemplate` | The `Beskar7Cluster` a `ClusterClass` stamps out. | You, when you use `ClusterClass` |
| `PhysicalHostPool` | Lets machines in other namespaces claim hosts from an admin namespace. Off by default. | A cluster admin |

## Examples

=== "PhysicalHost"

    A server and the Secret with its BMC credentials. The `bmc-addresses` annotation lists the BMCs these credentials may be sent to.

    ```yaml
    apiVersion: v1
    kind: Secret
    metadata:
      name: bmc-credentials
      namespace: hosts
      annotations:
        beskar7.infrastructure.cluster.x-k8s.io/bmc-addresses: "10.0.10.21"
    stringData:
      username: "<bmc-username>"
      password: "<bmc-password>"
    ---
    apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
    kind: PhysicalHost
    metadata:
      name: r12-04
      namespace: hosts
      labels:
        node-role: worker
    spec:
      redfishConnection:
        address: "https://10.0.10.21"
        credentialsSecretRef: bmc-credentials
    ```

=== "Beskar7MachineTemplate"

    What each node gets: which hosts it may claim, the inspector to boot, the image to write and the hardware it needs.

    ```yaml
    apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
    kind: Beskar7MachineTemplate
    metadata:
      name: workers
      namespace: hosts
    spec:
      template:
        spec:
          hostSelector:
            matchLabels:
              node-role: worker
          inspectionImageURL: "https://boot.example.com/inspector"
          targetImageURL: "http://images.example.com/kairos-k3s.raw"
          targetImageDigest: "sha256:<sha256-of-the-image>"
          hardwareRequirements:
            minCPUCores: 8
            minMemoryGB: 32
            minDiskGB: 200
    ```

=== "Beskar7Cluster"

    beskar7 does not create a load balancer, so you give it the control-plane endpoint.

    ```yaml
    apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
    kind: Beskar7Cluster
    metadata:
      name: prod
      namespace: hosts
    spec:
      controlPlaneEndpoint:
        host: "10.0.20.10"
        port: 6443
    ```

=== "PhysicalHostPool"

    Lets the `team-a` namespace claim hosts kept in `beskar7-hosts`. Needs the manager flag `--enable-host-pools`.

    ```yaml
    apiVersion: infrastructure.cluster.x-k8s.io/v1beta2
    kind: PhysicalHostPool
    metadata:
      name: default
    spec:
      hostNamespaces:
      - beskar7-hosts
      namespaceSelector:
        matchExpressions:
        - key: kubernetes.io/metadata.name
          operator: In
          values: [team-a]
    ```

The full, lab-tested set (namespace, Secrets, `Cluster`, `Machine` and bootstrap data) is [`examples/kairos-k3s-node.yaml`](https://github.com/beskar7/beskar7/blob/v0.17.0/examples/kairos-k3s-node.yaml).

## How a node is provisioned

--8<-- "host-states.svg"

1. Cluster API creates a `Beskar7Machine`. It claims an `Available` host that matches its `hostSelector` and failure domain. The host is now `InUse`.
2. beskar7 tells the BMC to boot from the network once, and powers the host on. The host boots the inspector over iPXE (`Inspecting`).
3. The inspector reports the CPUs, memory, disks and NICs. If the host is smaller than `hardwareRequirements`, the machine fails with `HardwareRequirementsNotMet`.
4. The inspector downloads your image, checks its SHA-256 against `targetImageDigest`, writes it to disk and adds the node's bootstrap data (`Deploying`). The image can be Kairos, or a cloud image such as Ubuntu with [`targetImageLayout: Generic`](beskar7machine.md#cloud-images-targetimagelayout-generic).
5. The host boots into its OS and joins the cluster (`Ready`). With inspector v0.9.0 the inspector powers the host off after the write, and beskar7 powers it on into the new OS.

When the machine is deleted the host goes back to `Available`, after wiping its disks if you set `spec.cleaning.mode: Metadata`.

You can also inspect a host before any machine claims it, with an [onboarding run](physicalhost.md#onboarding).

## Next

- [Installation](installation.md), then [iPXE setup](ipxe-setup.md) for the boot network.
- [Quick start](quick-start.md) to provision your first host.
- [Architecture](architecture.md) for how the pieces talk to each other.
