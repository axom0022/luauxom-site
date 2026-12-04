# Vercel frontend + Render API deployment

The current app is not a static-only site: the deobfuscation, rename, and authorized-fetch APIs spawn Python, Lua, and Node tools. Keep the frontend on Vercel and run the API in the included Docker web service on Render. Do not deploy only the static frontend and expect tool calls to work.

## API service (Render)

1. Publish this project to a Git repository that your Render account can access. The repository must include `Dockerfile`, `render.yaml`, `vendor/tools/`, and the root package lockfile.
2. In Render, create a Blueprint from that repository and apply `render.yaml`. It builds the Docker API image and uses `/healthz` as the health check. The plan is set to `free` to avoid an unapproved charge; expect cold starts, resource limits, and possible failures/timeouts for heavier deobfuscation jobs. Upgrade only if you approve the cost.
3. After Render creates the service, copy its public HTTPS origin, for example `https://luauxom-api.onrender.com` (no trailing slash).
4. In the Render service environment, set `ALLOWED_ORIGINS` to the exact Vercel site origin and any custom site origin, comma-separated. Vercel deployment origins ending in `.vercel.app` are allowed by the API CORS rule; add custom domains explicitly.
5. Verify `https://<render-service>/healthz`, then `/api/tools/health`. HideLat requires Lua 5.3. MoonVeil requires its pinned Python dependencies. 77fuscator still lacks upstream stage-two source lifting; its availability is not a claim of source recovery.

## Frontend (Vercel)

1. Import `axom0022/luauxom-site` from GitHub as a Vercel project. Use the Vite preset, install command `npm ci`, build command `npm run build`, and output directory `dist`. The checked-in `vercel.json` enables SPA route fallback.
2. Set the Vercel environment variable `VITE_API_BASE_URL` for Production, Preview, and Development to the Render HTTPS origin (no trailing slash). If using a custom frontend domain, add that exact origin to Render's `ALLOWED_ORIGINS` too.
3. Redeploy after setting the variable because Vite embeds it at build time.
4. Test the live app's Detect, Rename, and a known supported deobfuscation sample. The frontend can render without the API, but backend actions require the Render URL.

## Local checks

```sh
npm ci
npm run build
npm run test:integrations
node --check server.mjs
```

The Docker image installs Python dependencies, a Lua 5.3-compatible interpreter, and vendored upstream CLI packages. It includes the tool repositories in `vendor/tools/`; keep their license notices and upstream attribution with the project. Never put deployment tokens in this repository, a Vite variable, or a committed `.env` file. Rotate any credential that has been pasted into a chat or source file before using it.
