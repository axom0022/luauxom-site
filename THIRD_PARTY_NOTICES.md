# Third-party notices

This site invokes standalone open-source command-line projects for selected tool routes. Deployment copies are vendored under `vendor/tools/` so the container build can package the API; each upstream project retains its own license and notices. Review the per-project licenses in those directories before redistributing a built image.

- Voltfuscator deobfuscator: https://github.com/axom0022/voltfuscator-deobfuscator-byaxom (MIT; Axom, 2026).
- MoonVeil deobfuscator: https://github.com/axom0022/moonveil-deobfuscator-byaxom (see the upstream LICENSE and bundled third-party notices).
- MoonSec deobfuscator: https://github.com/axom0022/moonsec-deobfuscator-byaxom.
- IronBrew2 deobfuscator: https://github.com/axom0022/ironbrew2-deobfuscator.
- wYnFuscate deobfuscator: https://github.com/axom0022/wynfuscate-deobf-byaxom.
- LuaObfuscator deobfuscator: https://github.com/axom0022/luaobfuscator-deobf-byaxom.
- 77fuscator deobfuscator: https://github.com/axom0022/77fuscator-deobfuscator-byaxom.
- HideLat deobfuscator: https://github.com/axom0022/hidelat-deobfuscator-byaxom.
- Prometheus deobfuscator: https://github.com/axom0022/prometheus-deobfuscator-byaxom.
- Luau renamer: https://github.com/axom0022/luau-renamer-by-axom.

The sample fixtures `public/samples/voltfuscator-v8-1-normal.lua`, `public/samples/moonveil-v1-4-5.lua`, and `public/samples/wynfuscate-v15-sample.lua` are upstream test samples from the corresponding repositories above. They are included to make the matching tool pages exercisable; see the upstream sample directories and licenses.

The whitelist-fetcher repository is linked for reference only. The site does not implement bypass of third-party whitelist or authentication checks. The existing Fetcher is intended for public or user-authorized URLs.
