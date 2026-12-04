# Host UI source notices

`src/components/ui/{button,input,badge,table,textarea}.tsx`,
`src/hooks/use-auto-space.ts`, and `src/lib/utils.ts` are CARE UI source reused
through the host's documented `clone-component` tool from
`ohcnetwork/care_fe@ce84840af1d125808d0f202285c530648d00da0b` (MIT).
The license is preserved in `CARE-UI-LICENSE`. No excluded imaging repository
was accessed. Exact third-party dependency versions are in package-lock.json.

The host supplies its semantic theme and application shell. The remote builds
utility CSS without global preflight and adds only scoped `ci-*` styles.

The official @originjs/vite-plugin-federation build plugin and generated runtime
helpers retain the Mulan Permissive Software License, Version 2. Its full text is
preserved in LICENSES/MulanPSL-2.0.txt.

This MIT grant covers new CARE Imaging frontend code and the listed CARE UI
source. Independently licensed installed dependencies retain their own licenses;
it does not relicense upstream artifacts. The exact versions and upstream
licenses are recorded by package-lock.json and the generated SBOM.

The production asset distribution includes LICENSE, CARE-UI-LICENSE, this NOTICE,
and LICENSES/MulanPSL-2.0.txt through Vite's supported public directory copying.
