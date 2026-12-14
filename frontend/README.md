# Frontend (Vite + React + TypeScript + Tailwind)

Pages: Login, Overview, Claims queue (virtualised, filters and sort in the URL), Claim detail.

Needs Node 24 LTS. On this server Node is installed privately at `~/.local/node` (no sudo):
`export PATH=~/.local/node/bin:$PATH`

    npm install        # once
    npm run dev        # http://localhost:5173, proxies /api to the backend on 127.0.0.1:8000
    npm test           # vitest (jsdom)
    npm run typecheck && npm run build

Set `VITE_API_TARGET` if the API is not on 127.0.0.1:8000.
