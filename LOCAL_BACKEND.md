# Local LuauXom backend

The specialist tools call the Express API; running only the Vite static site does not provide `/api` execution. Use the bundled development launcher from this project root:

```sh
npm ci
sudo apt-get install -y lua5.3
python3 -m pip install -e ../tools/moonveil-axom/moonveil-deobfuscator
npm run dev:full
```

Vite binds to `0.0.0.0:5173` and proxies `/api/*` to the Express service on `127.0.0.1:4173`. For a built single-process server, use `npm run build && npm start`.

By default, the backend finds its command-line tools in `../tools` (the workspace layout uses `/home/user/tools`). Override with `LUAUXOM_TOOLS_DIR` when the tool checkout directory differs. The upstream tools listed on `/repos` must be present there with their documented runtime dependencies. `GET /api/tools/health` reports which entrypoints are available and whether MoonVeil imports successfully.

## Tool status semantics

- Voltfuscator uses the upstream full-recovery CLI gate. If the CLI cannot reconstruct source, the request fails and is not silently replaced with a generic cleanup result.
- MoonVeil is an analysis/profile tool. Its exported readable candidate is shown only with an explicit warning and its upstream report; it is not marked recovered or equivalence-proven.
- wYnFuscate output is selected only from the upstream `.deobf.lua` lift artifact, never the accompanying `.txt` diagnostics; it is still marked as an unverified candidate.
- The linked 77fuscator revision currently has no stage-two source-lift file. It can unpack some chunks, but the site rejects its diagnostic text as output.
- Whitelist/auth fetcher code is not integrated. The site will not bypass third-party access controls; use the generic Fetcher only for a public URL or a source you are authorized to retrieve.

## Hosting note

The current Vercel project list has no LuauXom project. The checked-in Vercel configuration only serves the static SPA; it does not provision this Python-backed Express API or its external CLI dependencies. Therefore these backend tools are verified for the local Express deployment, not for a Vercel production deployment. Do not deploy the static-only configuration as if `/api` tools were live; a production API host and deployment wiring are needed first.
