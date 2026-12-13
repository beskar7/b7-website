# Documentation

> **Audience:** Operators · Developers

beskar7 is a Cluster API infrastructure provider for bare-metal hosts. It turns a rack of servers with Redfish BMCs into Cluster API machines: it powers a host on, network-boots an inspection image over iPXE, validates the hardware report, writes a digest-pinned whole-disk image to the target disk and hands the host the machine's bootstrap data. This documentation describes release `v0.15.1`. Where a page and the code disagree, the code wins.

## Start here

Read these four pages in order to get one host provisioned:

1. [Concepts](introduction.md): what each resource is and how a node gets provisioned.
2. [Installation](installation.md): prerequisites, then Helm, clusterctl or release manifests.
3. [iPXE setup](ipxe-setup.md): the DHCP and HTTP boot infrastructure the hosts boot from.
4. [Quick start](quick-start.md): enrol a host, then provision it.

Before you buy or repurpose hardware, check [Hardware compatibility](hardware-compatibility.md). The example manifests are in the [`examples/` directory](https://github.com/beskar7/beskar7/tree/v0.15.1/examples) of the repository.

## By task

### Install and upgrade

- [Installation](installation.md): Helm, clusterctl and release-manifest installs, `clusterctl move`, verifying signed images.
- [Upgrading](upgrading.md): the order of an upgrade, and a section per release with what to do first.
- [Deployment best practices](deployment-best-practices.md): production deployment guidance.
- [Resource planning](resource-planning.md): sizing the controller and the inspection footprint.

### Prepare hosts and images

- [iPXE setup](ipxe-setup.md): DHCP, the boot server and the kernel command line the inspector receives.
- [Building a target image](building-images.md): a raw Kairos image, and the image-side stages beskar7 expects in `COS_OEM`.
- [Hardware compatibility](hardware-compatibility.md): BMC requirements and what has been tested.

### Run and troubleshoot

- [State management](state-management.md): the `PhysicalHost` lifecycle, what drives each transition, and how to recover.
- [Advanced usage](advanced-usage.md): the bootstrap-data flow and hardware requirements.
- [Troubleshooting](troubleshooting.md): diagnostic procedures for common failures.
- [Metrics](metrics.md): the Prometheus metrics the manager registers.

### Look up a resource or field

- [API reference](api-reference.md) and the [generated CRD reference](reference/crd-reference.md): every field of the `v1beta2` API.
- Per resource: [PhysicalHost](physicalhost.md), [PhysicalHostPool](physicalhostpool.md), [Beskar7Machine](beskar7machine.md), [Beskar7MachineTemplate](beskar7machinetemplate.md), [Beskar7Cluster](beskar7cluster.md), [Beskar7ClusterTemplate](beskar7clustertemplate.md).
- [Architecture](architecture.md): the controllers, the callback server and the inspection workflow.
- [Inspector contract](inspector-contract.md): the wire contract between the controller and `beskar7-inspector`.

### Secure an install

- [Security overview](security/index.md): the controls the manager enforces.
- [Security configuration](security/configuration.md): TLS, credentials and manager flags.
- [RBAC hardening](security/rbac-hardening.md): the deployed roles and why.
- [Security troubleshooting](security/troubleshooting.md): diagnosing a failing control.

### Contribute

- [Development setup](development-setup.md): clone, build, test and deploy from source.
- [Smoke testing](smoke-testing.md): the end-to-end harness (`make smoke`) against a live kind cluster.
- [CI/CD and testing](ci-cd-and-testing.md): test expectations and the release workflow.
