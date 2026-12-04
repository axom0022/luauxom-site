# LuauXom Site

Luau/Lua analysis and deobfuscation UI with a separate Node/Python/Lua API service.

## Run locally

```sh
npm ci
npm run dev:full
```

The dev launcher serves the UI and local API. Some tools need Python packages and a Lua 5.3-compatible interpreter; see `LOCAL_BACKEND.md`.

## Deploy

The supported deployment layout is a static frontend on Netlify plus the containerized API on Render. Follow [`DEPLOYMENT.md`](./DEPLOYMENT.md). A static-only deploy does not include tool execution.

## Limitations and third-party code

Tool output support depends on upstream coverage. MoonVeil and wYnFuscate candidate outputs are unverified; 77fuscator's linked upstream does not implement its stage-two source lift; the whitelist/auth fetcher is not integrated. See [`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md) and the individual license files under `vendor/tools/`.
