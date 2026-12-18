# Cloudflare Gateway Integration

## Worker source
Use `cloudflare/worker.js` as the Cloudflare Worker entry point. Keep the existing
Worker secrets configured as `APP_API_KEY` and `GITHUB_TOKEN`; do not put either
secret in source code or commit it to GitHub.

## API
- `GET /health`: public health check.
- `GET /boards`: authenticated board registry response.
- `POST /compile`: authenticated JSON body `{ "code": "...", "board_id": "arduino_uno" }`.
- `GET /status?request_id=<uuid>`: authenticated build status.
- `GET /firmware?request_id=<uuid>`: authenticated ZIP artifact download.

The Worker also accepts the legacy Android payload `{ "code": "...", "board": "esp32" }`
and maps it to `esp32_devkit` so the previous ESP32 app request format remains compatible.

## Deploy
1. Open the Cloudflare dashboard and select the existing `codecraft-gateway` Worker.
2. Replace its script with the complete contents of `cloudflare/worker.js`.
3. Confirm `APP_API_KEY` and `GITHUB_TOKEN` remain configured as Worker secrets.
4. Deploy, then test `/health` and authenticated `/boards`.

Do not paste either secret into chat, source code, screenshots, or GitHub.
