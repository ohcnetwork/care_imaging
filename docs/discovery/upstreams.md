# Upstream selection and supply-chain discovery

Inspected 2026-12-04. This records source/registry evidence and candidate pins; it is not a release approval or DICOM conformance statement. Runtime evidence is maintained by the separate synthetic proof. No existing CARE radiology code or care-ecosystem viewer was read, copied, imported, or used.

## Enterprise archive candidate; first runtime attempt blocked

`orthancteam/orthanc:26.11.1@sha256:25738bcd515926ac8d33cacf09729a410a32c0a65d6cb8e61bd86fce81a4cd30`

The Orthanc Book [documents both upstream image families](https://orthanc.uclouvain.be/book/users/docker.html). `orthancteam/orthanc` is the upstream partner's maintained image with documented component versions and configuration support. This is not the third-party `radpointhq/orthanc-s3-storage` plugin. Use the upstream Orthanc object-storage implementation. Only explicitly required plugins should be enabled.

The registry index digest above was returned by Docker Hub's [tag endpoint](https://hub.docker.com/v2/repositories/orthancteam/orthanc/tags/26.11.1). Do not substitute `latest`. Architecture manifests and runtime versions must also be captured by the proof.

The upstream builder source inspected at commit [`487e22a26028dbb213cbf97839949e0044f01604`](https://github.com/orthanc-server/orthanc-builder/tree/487e22a26028dbb213cbf97839949e0044f01604) declares these component pins in [build-matrix.json](https://github.com/orthanc-server/orthanc-builder/blob/487e22a26028dbb213cbf97839949e0044f01604/build-matrix.json); [release notes](https://github.com/orthanc-server/orthanc-builder/blob/487e22a26028dbb213cbf97839949e0044f01604/release-notes-docker-images.md) give the upgrade history:

| Component | Source release | License discovery | Validation status |
| --- | --- | --- | --- |
| Orthanc | `Orthanc-1.13.1` | GPLv3 or later | Runtime `/system` must confirm |
| DICOMweb | `OrthancDicomWeb-1.24` | AGPLv3 or later; release COPYING inspected | STOW/QIDO/WADO proof only; see evidence |
| PostgreSQL index/storage | `OrthancPostgreSQL-11.0` | Builder describes AGPL; exact distribution notice review pending | Included upstream, provider/profile test pending |
| AWS S3 object storage | `2.5.4` | Builder describes AGPL; exact distribution notice review pending | Included upstream, AWS/MinIO profile test pending |
| Worklists | `1.0.0`, Git commit `f67e29799758ee222c4eb5a787b92d3033a734ea` | AGPLv3 or later; release LICENSE inspected | M3 contract testing pending |

The attempted pull of this image failed during extraction with `no space left on device` on the selected environment's managed Docker VFS storage. It did not start successfully and none of these components may be called runtime-tested on that basis. Preserve the proof's failure log. No shared daemon configuration/storage changes are authorized by this fallback decision.

This establishes upstream packaging compatibility, not proven performance, durability, or production compatibility. In particular, filesystem/SQLite success cannot validate PostgreSQL+S3. PostgreSQL server and S3 provider versions are not selected for shipping until their actual profile is exercised. The archive process owns its index and object namespace.

## Smaller official runtime fallback

The official [jodogne image family](https://orthanc.uclouvain.be/book/users/docker.html) provides this registry-verified candidate:

`jodogne/orthanc-plugins:1.13.1@sha256:fcce4cfa93f6e98da82457a43c70b580b3ae6d07e9bbbcb837aee656309e03fa`

Its inspected manifest has 12 layers totaling about 285 MB compressed and targets linux/amd64. Its source build family is [`jodogne/OrthancDocker`](https://github.com/jodogne/OrthancDocker); the currently inspected source commit `5e037e116e025d1b2ee9551002c4f318fcf2c015` is not established as the image's exact build source. The immutable registry digest identifies the actual artifact. Do not infer the bundled plugin versions from its core version tag or substitute the Orthanc Team table above.

The synthetic runtime proof successfully launched this smaller image and captured `/system` **Orthanc 1.13.1** and `/plugins/dicom-web` **DICOMweb 1.24**, with only the DICOMweb shared library enabled. Its archive checks observed STOW of 16 generated CT instances, QIDO instance count 16, byte-identical original WADO retrieval for all 16 instances, exact frame bytes, and anonymous retrieval denied with HTTP 401. These are bounded runtime observations in [the proof](../runtime-proof.md), not evidence for the unstarted Orthanc Team image or its PostgreSQL/S3/worklist profile. The independent OHIF rendering result is reported with that proof.

This broad image also bundles unused optional plugins, including its own viewer plugins. Load only the explicit DICOMweb shared library for the proof, not the whole plugin directory. The dependency check of the standalone OHIF lock below does not certify every unused artifact in the archive image as AI-free. The full artifact SBOM and removal/selection of unneeded runtime artifacts remain shipping gates.

## Viewer selection: failed no-AI assumption

The current stable OHIF release inspected was `v3.13.18`, commit [`164d3f6e5594978f4bea029b29dfc6f5f5677e22`](https://github.com/OHIF/Viewers/tree/164d3f6e5594978f4bea029b29dfc6f5f5677e22), image `ohif/app:v3.13.18@sha256:1e9474b8183ad66e5cc1f6bda2ba10796bae4f86b64a70d224693029b5d9a875`. Its [Cornerstone extension package](https://github.com/OHIF/Viewers/blob/164d3f6e5594978f4bea029b29dfc6f5f5677e22/extensions/cornerstone/package.json) declares Cornerstone3D `5.6.8` **and `@cornerstonejs/ai` `5.6.8`**. Sampled `v3.10.0`, `v3.10.4`, `v3.11.0`, and `v3.12.5` also declare that package. No external AI account or inference service is required for normal viewing, but that alone does not meet a literal no-AI-dependency requirement. The current image must not be silently represented as meeting that requirement.

For the isolated, synthetic M0 proof only, select upstream OHIF `v3.9.3`:

`ohif/app:v3.9.3@sha256:923bd7badd4b727adf4fea4d1fc02f825b005bc91e0e3715868c24695ba9dfc6`

This tag is amd64-only in the registry. Annotated tag `39f383e49467c0fc64cfbd9cca4ae55f5039e5eb` peels to commit [`b7b53be671057e6fec1fd0055ed34882475d792e`](https://github.com/OHIF/Viewers/tree/b7b53be671057e6fec1fd0055ed34882475d792e). Its [yarn.lock](https://github.com/OHIF/Viewers/blob/b7b53be671057e6fec1fd0055ed34882475d792e/yarn.lock) resolves `@cornerstonejs/core`, `tools`, `adapters`, and `dicom-image-loader` to `2.2.20`. A search of this full lock found no `@cornerstonejs/ai`, `onnx`, or `transformers` entries. This is bounded dependency evidence, not an exhaustive guarantee that no AI-related code exists anywhere in bundled artifacts.

**Shipping blocker:** this is a January 2025 viewer build, selected to investigate the no-AI constraint. It is not a security-cleared enterprise release candidate. Do not ship it on the basis of this proof. Before M1 viewer release selection, evaluate a maintained upstream configuration/build that excludes AI dependency, obtain an upstream-supported resolution, or explicitly revisit this requirement with the owner. No fork or unreviewed source patch is selected here. A complete SBOM, vulnerability review, notices, license review, and network-egress test remain required. Only the selected image's real synthetic rendering may be claimed by the proof.

## License and distribution boundary

OHIF and Cornerstone3D are MIT ([OHIF release LICENSE](https://github.com/OHIF/Viewers/blob/b7b53be671057e6fec1fd0055ed34882475d792e/LICENSE), [Cornerstone3D v2.2.20 LICENSE](https://github.com/cornerstonejs/cornerstone3D/blob/v2.2.20/LICENSE)). Keep their copyright and permission notices with distributed copies. Each transitive codec/WASM/browser/container dependency needs its own inventory; MIT at the application root is not a blanket license for all image contents.

Orthanc is a standalone GPL executable with AGPL plugins. The upstream [licensing guidance](https://orthanc.uclouvain.be/book/faq/licensing.html) explicitly distinguishes calling Orthanc over REST/DICOM from creating linked plugins or Lua/Python scripts. The proposed CARE code uses network protocols and does not link Orthanc libraries. Distribution of the images still requires preservation of licenses/notices and fulfillment of applicable corresponding-source obligations; modified AGPL components have network source-offer requirements. Review the actual artifacts with the release owner before shipping. Prefer MIT for independently authored CARE code; do not relabel bundled upstream artifacts.

The builder's [manual SBOM](https://github.com/orthanc-server/orthanc-builder/blob/487e22a26028dbb213cbf97839949e0044f01604/docker/SBOM.txt) explicitly lists only primary Orthanc dependencies, not plugins, and identifies an earlier image. It is insufficient as the shipping SBOM. No complete SBOM, signature verification, CVE scan, or independent security review has been completed in this discovery.

## Protocol and durability constraints

- [DICOMweb plugin](https://orthanc.uclouvain.be/book/plugins/dicomweb.html): use STOW/QIDO/WADO for standard operations; Orthanc REST remains necessary for supported changes/index/admin operations. A DICOMweb server is not an access-policy implementation. Default archive access must remain private.
- [PostgreSQL](https://orthanc.uclouvain.be/book/plugins/postgresql.html): select index enabled, PostgreSQL object storage disabled when using S3. The documented default index pool is 50 connections; explicitly cap per tenant and test it before capacity claims. Start with one archive writer per tenant. Upstream multiwriter capability does not prove the chosen deployment's consistency.
- [Object storage](https://orthanc.uclouvain.be/book/plugins/object-storage.html): upstream documents MinIO/Ceph compatibility, endpoint/region and virtual-addressing settings. This is not evidence that the selected provider/configuration is validated. Test hashes, restart/retry, partial failure, index/object backup consistency, encryption, bucket isolation, and restore. Never operate on live object keys or apply blind object expiration.
- [Worklists](https://orthanc.uclouvain.be/book/plugins/worklists-plugin-new.html): upstream plugin offers REST creation and C-FIND MWL. Configure station filters and explicit expiry/cancellation behavior; its default stable-study cleanup is not proof of completed acquisition. It must not expose draft orders. No simulator/hardware interop has yet been demonstrated.
- [Storage commitment](https://orthanc.uclouvain.be/book/users/storage-commitment.html): core supports asynchronous Push Model SCU and SCP. The documented default SCP checks instance presence and matching SOP class in the index; this is not independent proof of durable object recovery. SCU active reports are RAM-only and lost on restart, with bounded retention. The agent needs durable receipt/reconciliation and a tested custody policy before deleting edge data.
- MPPS is not established by selecting Orthanc or MWL. No tested upstream MPPS role has been identified for this release selection; the official plugin listing mentions third-party implementations. Keep MPPS unsupported until a focused official/upstream-supported plugin or pynetdicom service is contract-tested. Do not introduce Java/dcm4che as a production dependency solely because the book uses its simulator in examples.
- Transfer syntax and SOP-class support are a tested profile, not a claim based on codec packages being present. Initial proof supports only its generated single-frame CT fixtures with Explicit VR Little Endian (`1.2.840.10008.1.2.1`). JPEG, JPEG-LS, JPEG2000, RLE, HTJ2K, multiframe, DX/CR/US/MR, SR/SEG/PR, quantitative calibration, and MPR are unvalidated until explicitly tested.

## Reproduce selection evidence

These commands are read-only and require network access. Runtime smoke commands live with the proof.

```sh
docker --host=unix:///var/run/docker.sock buildx imagetools inspect orthancteam/orthanc:26.11.1
docker --host=unix:///var/run/docker.sock buildx imagetools inspect ohif/app:v3.9.3
curl --fail --silent https://raw.githubusercontent.com/orthanc-server/orthanc-builder/487e22a26028dbb213cbf97839949e0044f01604/build-matrix.json
curl --fail --silent https://raw.githubusercontent.com/OHIF/Viewers/b7b53be671057e6fec1fd0055ed34882475d792e/yarn.lock -o /tmp/care-imaging-ohif-yarn.lock
rg '@cornerstonejs/(core|tools|dicom-image-loader)@' /tmp/care-imaging-ohif-yarn.lock
# Expected exit 1 for the selected old proof lock; does not establish artifact-level absence:
rg '@cornerstonejs/ai|onnx|transformers' /tmp/care-imaging-ohif-yarn.lock
```
