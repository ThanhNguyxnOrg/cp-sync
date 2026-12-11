# Changelog

## v1.0.6

- Cache HackerRank custom assessments and detail responses without usable source for 30 days.
- Pace HackerRank detail requests and retry within a configurable time budget.

See [GitHub Releases](https://github.com/ThanhNguyxnOrg/cp-sync/releases) for earlier versions.

## [1.1.0] - 2026-12-05

### Features

- reconcile existing archive layouts and backfill statements ([2445277](https://github.com/ThanhNguyxnOrg/cp-sync/commit/244527714f8ae754a36a996fa0c2ed5e49f3ed9f))

### Bug Fixes and Performance

- update movable major tag references ([83bdf3f](https://github.com/ThanhNguyxnOrg/cp-sync/commit/83bdf3f6a7c1860d2fe3fb8ab59fe5c1757ed5a6))
- recognize judge language extensions ([1dd3d8b](https://github.com/ThanhNguyxnOrg/cp-sync/commit/1dd3d8b64fb3389ce999027edb02e925a3a8c2af))
- render judge statements as clean Markdown ([4bfa023](https://github.com/ThanhNguyxnOrg/cp-sync/commit/4bfa023b1e187b3297e537913f2b2f2cecacc5ad))
- render complete Codeforces problem statements ([519a2f0](https://github.com/ThanhNguyxnOrg/cp-sync/commit/519a2f048a3d4ba1293f6a5f537faa07be6292e1))

### Other changes

- ci: promote action major tags after stable releases ([405d994](https://github.com/ThanhNguyxnOrg/cp-sync/commit/405d99447162cf6290fb1a1c344acbaffc25584b))
- ci: probe Codeforces statement routes ([cae709d](https://github.com/ThanhNguyxnOrg/cp-sync/commit/cae709dcf90cd5785d9bd286d0eabd065a4e4365))
- ci: remove temporary Codeforces statement probe ([b067fa4](https://github.com/ThanhNguyxnOrg/cp-sync/commit/b067fa4ff27380aad7a9878f10c2b233b3d03aba))

## [1.2.0] - 2026-12-05

### Features

- archive problem statement images locally ([5104043](https://github.com/ThanhNguyxnOrg/cp-sync/commit/51040435c0fbbfcd58b60418f42fe44f16b3411d))

### Bug Fixes and Performance

- prioritize legacy HackerRank README replacements ([01f0135](https://github.com/ThanhNguyxnOrg/cp-sync/commit/01f013552d8298729b57823f96a64da9717b3dde))

### Other changes

- test: verify archived image assets in live sync ([fc6c186](https://github.com/ThanhNguyxnOrg/cp-sync/commit/fc6c186143284e8224c01cca7e37d0d6471e14b7))

## [1.2.1] - 2026-12-05

### Bug Fixes and Performance

- prefer accepted programs over plain-text answers ([687b235](https://github.com/ThanhNguyxnOrg/cp-sync/commit/687b235f9d0fdc666ef20d40eee30b4d640abeb4))

## [1.2.2] - 2026-12-05

### Bug Fixes and Performance

- remove verified superseded text answers ([aca86f7](https://github.com/ThanhNguyxnOrg/cp-sync/commit/aca86f7933f7a6e87daf5107ee4ccb915ff684c6))

## [1.2.3] - 2026-12-05

### Bug Fixes and Performance

- preserve Codeforces example line breaks ([9648f2d](https://github.com/ThanhNguyxnOrg/cp-sync/commit/9648f2dffcdf2ccfbbbbb904eaa0592e89e58140))

## [1.2.4] - 2026-12-05

### Bug Fixes and Performance

- render clean English AtCoder statements ([461e67c](https://github.com/ThanhNguyxnOrg/cp-sync/commit/461e67cfd3e57d5da3990d0b3185042c13e860c8))
- use a compatible User-Agent for AtCoder source ([c675b38](https://github.com/ThanhNguyxnOrg/cp-sync/commit/c675b38a575bd6330226478b741dd7251e971217))

## [1.2.5] - 2026-12-05

### Bug Fixes and Performance

- resolve AtCoder titles missing from the index ([b4590ae](https://github.com/ThanhNguyxnOrg/cp-sync/commit/b4590ae8c1d9a1316516eccebbddfcdbae3b0f07))

## [1.3.0] - 2026-12-05

### Features

- prepare SPOJ sync for authenticated archive runs ([2d8a368](https://github.com/ThanhNguyxnOrg/cp-sync/commit/2d8a36869509a43a83a9506492ce15b103891e15))
- prepare Kattis archives for daily sync ([095d500](https://github.com/ThanhNguyxnOrg/cp-sync/commit/095d500c11f190b051b8e3f8b2bc1e95b6f392b6))
- prepare the archive adapter for live sync ([ecdb425](https://github.com/ThanhNguyxnOrg/cp-sync/commit/ecdb425e7e6c6ebac2d0acbc21a5f39d159e87fb))
- prepare accepted submission archives for live sync ([021f78c](https://github.com/ThanhNguyxnOrg/cp-sync/commit/021f78c5d14ef5dc700f62960bcd5cb29521503b))

### Bug Fixes and Performance

- reuse merged language extension mappings ([536e940](https://github.com/ThanhNguyxnOrg/cp-sync/commit/536e940c5fd39e8ffa138a2aa0efe28d350047a3))

### Other changes

- chore: avoid overlapping the SPOJ adapter patch ([50a4561](https://github.com/ThanhNguyxnOrg/cp-sync/commit/50a45615c1265bc97965da039181ce2cb4a36ae1))

## [1.4.0] - 2026-12-05

### Features

- prepare archive sync for live testing ([3b5f238](https://github.com/ThanhNguyxnOrg/cp-sync/commit/3b5f2382e01eb3e811bd2c267eb1a9a59fd88acd))

## [1.4.1] - 2026-12-05

### Bug Fixes and Performance

- separate author and private Judge IDs ([f09ff00](https://github.com/ThanhNguyxnOrg/cp-sync/commit/f09ff002d458f089d594338223ec838f68e44045))

## [1.4.2] - 2026-12-05

### Bug Fixes and Performance

- distinguish source authentication errors from format errors ([9a590fc](https://github.com/ThanhNguyxnOrg/cp-sync/commit/9a590fc9a3e01ddeefdc2d210a71e4d2afa25b6f))
- recover exact recent activity timestamps ([e25fbfd](https://github.com/ThanhNguyxnOrg/cp-sync/commit/e25fbfd642abc2b475b87144d0a8d1df35ad05c1))

### Other changes

- docs: explain opt-in self-hosted sync for SPOJ and VNOJ ([082a9de](https://github.com/ThanhNguyxnOrg/cp-sync/commit/082a9dec561f7c7f63e37564a1aea64680ae2a70))

## [1.5.0] - 2026-12-05

### Features

- add opt-in browser profile fetch for SPOJ and VNOJ ([c9bf4cc](https://github.com/ThanhNguyxnOrg/cp-sync/commit/c9bf4cc511d110c83c7fbdf9e6fcd8cbeb86b701))
- add Windows one-time import script for SPOJ and VNOJ ([665c695](https://github.com/ThanhNguyxnOrg/cp-sync/commit/665c6951d6e54d65bf4b8d7508f5b4f2eccb4cfd))

## [1.5.1] - 2026-12-05

### Bug Fixes and Performance

- match Kattis CLI script login ([713dfd6](https://github.com/ThanhNguyxnOrg/cp-sync/commit/713dfd61517bb15df9458974e2da0a84cfd4cd0c))
- format AtCoder contest task labels in commit subjects ([e33bd9a](https://github.com/ThanhNguyxnOrg/cp-sync/commit/e33bd9a0665caa3151303369cb21a0b34dc73265))
- open a pull request instead of pushing to main in import script ([abe6b20](https://github.com/ThanhNguyxnOrg/cp-sync/commit/abe6b2067635ca1001e2154ec072b74f37a6f5b8))

## [1.6.0] - 2026-12-05

### Features

- include DMOJ in the Windows one-time import ([e54b428](https://github.com/ThanhNguyxnOrg/cp-sync/commit/e54b428aa6b3f35c2369a70e4fa113dda13a9f69))
- add cross-platform local submission imports ([1d75240](https://github.com/ThanhNguyxnOrg/cp-sync/commit/1d75240b5f8e68a9f3857331c9520129c0724275))

### Bug Fixes and Performance

- archive structured problem statements ([7f4c9e2](https://github.com/ThanhNguyxnOrg/cp-sync/commit/7f4c9e22699b92c680da83484ea042865bdf950d))

### Other changes

- docs: document Kattis setup ([7c75688](https://github.com/ThanhNguyxnOrg/cp-sync/commit/7c75688ffe3e61e2582c2c58633e5b60d91b5aa4))
- docs: clarify DMOJ token and cookie configuration ([c438b76](https://github.com/ThanhNguyxnOrg/cp-sync/commit/c438b76852cb5362d3653a315d89e694cb983dc8))
- docs: clarify one-time SPOJ and VNOJ imports ([dffa12f](https://github.com/ThanhNguyxnOrg/cp-sync/commit/dffa12f8b48d265434b3af6bcb990f4162d81c6a))
- docs: use the stable v1 import script ([bde7bfb](https://github.com/ThanhNguyxnOrg/cp-sync/commit/bde7bfbbc2d97a94b5b933ae76e63f51b38c9373))
- docs(codechef): explain exact recent activity timestamps ([f6341c6](https://github.com/ThanhNguyxnOrg/cp-sync/commit/f6341c6bdead79d026d14dca52fa10d2b7b90984))

## [1.6.1] - 2026-12-05

### Bug Fixes and Performance

- use consistent Kattis request headers ([33421a5](https://github.com/ThanhNguyxnOrg/cp-sync/commit/33421a5558b1b8431ed7b5d2c54190eaea79f252))

### Other changes

- docs: clarify Timus source diagnostics ([5db5a18](https://github.com/ThanhNguyxnOrg/cp-sync/commit/5db5a183fed0ea09e4a46bb625fcfafaaf4ec324))

## [1.6.2] - 2026-12-05

### Bug Fixes and Performance

- include practice and learning path submissions ([45c126a](https://github.com/ThanhNguyxnOrg/cp-sync/commit/45c126af938a0242d216bdaef6c59e05a7a05428))

## [1.6.3] - 2026-12-05

### Bug Fixes and Performance

- explain gaps in accepted submission coverage ([77b47f0](https://github.com/ThanhNguyxnOrg/cp-sync/commit/77b47f033db0d8eb433a9112104841b6799835bc))

### Other changes

- docs: reflect released v1 importers ([daf3b49](https://github.com/ThanhNguyxnOrg/cp-sync/commit/daf3b4906e855a39e6fc740258dba4edcade7e71))

## [1.7.0] - 2026-12-05

### Features

- let users choose an installed browser for sign-in ([c95e9ce](https://github.com/ThanhNguyxnOrg/cp-sync/commit/c95e9cea8068655dd807738ee8d866d680e2b9e0))
- attach to a user-started browser over local CDP for SPOJ and VNOJ ([f8ab3ce](https://github.com/ThanhNguyxnOrg/cp-sync/commit/f8ab3ce33986ca4d00650509eb47bb7cac75eb50))

### Bug Fixes and Performance

- add safe Kattis history 403 diagnostics ([7e6f611](https://github.com/ThanhNguyxnOrg/cp-sync/commit/7e6f6114d32c3dedf5534f4e089577dfad139550))
- skip the VNOJ cookie when attached to a browser ([259c0ed](https://github.com/ThanhNguyxnOrg/cp-sync/commit/259c0edb4a62019066ba11bc922244dd4d73e043))

### Other changes

- docs: link one-time local import guide from README ([0711b77](https://github.com/ThanhNguyxnOrg/cp-sync/commit/0711b77ef265e1c19263041f3e5628fe0557953a))
- docs: document browser CDP attach and installed browser choice ([fefdbe6](https://github.com/ThanhNguyxnOrg/cp-sync/commit/fefdbe65f23e92656e8fdd02a64c2cb6d4bbe8b6))

## [1.8.0] - 2026-12-06

### Features

- support Kattis web login for history ([b2bebd9](https://github.com/ThanhNguyxnOrg/cp-sync/commit/b2bebd9b3dc534bc8b2be6c8b53fc791dc463351))

### Bug Fixes and Performance

- reinstall cp-sync on every import run so stale installs are replaced ([9f521c6](https://github.com/ThanhNguyxnOrg/cp-sync/commit/9f521c64e7fde28be6b249bdaa2c093e74343744))

## [1.8.1] - 2026-12-06

### Bug Fixes and Performance

- fall back to Kattis password when cookie expires ([aa64ed2](https://github.com/ThanhNguyxnOrg/cp-sync/commit/aa64ed2edb323bd545dbef07cb66efb0963b602b))

## [1.9.0] - 2026-12-06

### Features

- add opt-in DMOJ browser mode ([722095a](https://github.com/ThanhNguyxnOrg/cp-sync/commit/722095a7dc25ce4d9b36d2dbf876d77dd5f5a41a))

### Bug Fixes and Performance

- recover SPOJ and VNOJ submission history ([c18a143](https://github.com/ThanhNguyxnOrg/cp-sync/commit/c18a143f2b4498370571abf83021f2308f966bc1))

## [1.9.1] - 2026-12-06

### Bug Fixes and Performance

- handle Windows import preview failures ([7ea53ba](https://github.com/ThanhNguyxnOrg/cp-sync/commit/7ea53ba238a5641375a649d4a10159de7ecabdec))

## [1.9.2] - 2026-12-06

### Bug Fixes and Performance

- parse Kattis same-day submission times ([8da9232](https://github.com/ThanhNguyxnOrg/cp-sync/commit/8da9232e56dada52992e22e5ce5cf3b5d22b92f9))
- archive VNOJ statements and normalize DMOJ-family metrics ([0e747c2](https://github.com/ThanhNguyxnOrg/cp-sync/commit/0e747c2474c98ab7969652dca954add1ddada9b3))
- write archive text files with LF line endings ([9d7cf22](https://github.com/ThanhNguyxnOrg/cp-sync/commit/9d7cf2274d37abaa2d1db072d5d5e924881a2d35))

## [1.9.3] - 2026-12-06

### Bug Fixes and Performance

- ship timezone data for Windows imports ([5bc0036](https://github.com/ThanhNguyxnOrg/cp-sync/commit/5bc00367d166c29a48c25e4a26de516cc89c5008))
- use signed-in browser session for DMOJ source ([0fb330c](https://github.com/ThanhNguyxnOrg/cp-sync/commit/0fb330c30287083430c25402c6453df2a78584e0))

## [1.9.4] - 2026-12-06

### Other changes

- Wait for visible browser navigation during local imports ([cbf3544](https://github.com/ThanhNguyxnOrg/cp-sync/commit/cbf354469b198e39f46cb29c2d6ddf1b86581a0b))

## [1.9.5] - 2026-12-06

### Other changes

- Read verified SPOJ status from the visible CDP tab ([874023e](https://github.com/ThanhNguyxnOrg/cp-sync/commit/874023ee07c32d394830ae3e4f673eb94e63e429))

## [1.9.6] - 2026-12-06

### Other changes

- Read SPOJ source downloads in browser mode ([1d6a45b](https://github.com/ThanhNguyxnOrg/cp-sync/commit/1d6a45b8d2a1e65bf3fda1e014f6b1ab29c68f08))

## [1.10.0] - 2026-12-11

### Features

- support unlimited statement image backfill and safe SVGs ([6a11abd](https://github.com/ThanhNguyxnOrg/cp-sync/commit/6a11abd2f124c3f11f91b8d116684d1401f8b49a))

## [1.10.1] - 2026-12-11

### Bug Fixes and Performance

- recover statement images with mislabeled MIME types and SVG doctype ([a204df2](https://github.com/ThanhNguyxnOrg/cp-sync/commit/a204df293e43c58285bba1145a1f48a7f23dc492))

## [1.11.0] - 2026-12-11

### Features

- add Kilonova submission sync ([88f3a78](https://github.com/ThanhNguyxnOrg/cp-sync/commit/88f3a78d800f64e7732a89b5dae66091570763dd))

