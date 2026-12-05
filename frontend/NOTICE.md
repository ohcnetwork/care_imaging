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

Additional CARE UI primitives (Card, Frame, Typography, Tabs, Select, Label,
Field, Dialog, AlertDialog, Alert, Empty, Spinner, InputGroup and FilterSelect,
including their local helper dependencies) were copied with CARE's documented
clone-component helper from the same licensed pinned care_fe source above.
The host's compatibility fixes are retained. Official CareUI at
f06d245b42dd5c58839dfeb0f2def2e7e40715a0 is a design reference; no unreviewed
implementation from its documentation repository is redistributed here.

The unmodified state-variant CSS is from shadcn 4.23.1's dist/tailwind.css,
installed in the pinned CARE host. Its MIT copyright and grant are retained in
LICENSES/shadcn-MIT.txt. Fonts and theme values are inherited from the host; this
remote does not bundle additional fonts or override global theme variables.
