const OWNER = "adabbu466-commits";
const REPO = "codecraft-esp32-compiler";
const WORKFLOW = "multi-board-compile.yml";
const API = "https://api.github.com";
const MAX_CODE_BYTES = 50000;

function json(data, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Headers": "Content-Type, X-CodeCraft-Key",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      ...extraHeaders
    }
  });
}

async function github(path, env, options = {}) {
  return fetch(`${API}${path}`, {
    ...options,
    headers: {
      "Accept": "application/vnd.github+json",
      "Authorization": `Bearer ${env.GITHUB_TOKEN}`,
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "CodeCraft-Compiler-Gateway",
      ...(options.headers || {})
    }
  });
}

function isAuthorized(request, env) {
  const provided = request.headers.get("X-CodeCraft-Key") || "";
  return Boolean(env.APP_API_KEY && provided && provided === env.APP_API_KEY);
}

function validRequestId(id) {
  return typeof id === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(id);
}

function normalizeBoardId(body) {
  const raw = String(body.board_id || body.board || "esp32").toLowerCase();
  // Keep compatibility with the previous Android app, which sends board="esp32".
  if (raw === "esp32") return "esp32_devkit";
  return raw;
}

async function getBoardRegistry(env) {
  const response = await github(`/repos/${OWNER}/${REPO}/contents/config/boards.json?ref=main`, env);
  if (!response.ok) {
    const detail = (await response.text()).slice(0, 1000);
    throw new Error(`Board registry lookup failed (${response.status}): ${detail}`);
  }
  const file = await response.json();
  const decoded = atob(file.content.replace(/\s/g, ""));
  const bytes = Uint8Array.from(decoded, c => c.charCodeAt(0));
  return JSON.parse(new TextDecoder().decode(bytes));
}

async function findRun(requestId, env) {
  const response = await github(`/repos/${OWNER}/${REPO}/actions/workflows/${WORKFLOW}/runs?branch=main&event=workflow_dispatch&per_page=100`, env);
  if (!response.ok) {
    const detail = (await response.text()).slice(0, 1200);
    throw new Error(`GitHub run lookup failed (${response.status}): ${detail}`);
  }
  const data = await response.json();
  const suffix = ` - ${requestId}`;
  return (data.workflow_runs || []).find(run =>
    typeof run.display_title === "string" && run.display_title.startsWith("CodeCraft ") && run.display_title.endsWith(suffix)
  ) || null;
}

function boardIdFromRun(run) {
  const match = /^CodeCraft ([a-z0-9_]+) build - [0-9a-f-]+$/i.exec(run?.display_title || "");
  return match ? match[1] : null;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "Content-Type, X-CodeCraft-Key",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Max-Age": "86400"
      }});
    }

    if (url.pathname === "/" || url.pathname === "/health") {
      return json({ service: "CodeCraft Gateway", status: "online", compiler: "GitHub Actions Multi-Board", workflow: WORKFLOW });
    }

    if (!env.APP_API_KEY || !env.GITHUB_TOKEN) return json({ error: "Worker secrets are not configured" }, 503);
    if (!isAuthorized(request, env)) return json({ error: "Unauthorized" }, 401);

    try {
      if (url.pathname === "/boards" && request.method === "GET") {
        const registry = await getBoardRegistry(env);
        return json({ success: true, schema_version: registry.schema_version, boards: registry.boards });
      }

      if (url.pathname === "/compile" && request.method === "POST") {
        let body;
        try { body = await request.json(); }
        catch { return json({ error: "Request body must be valid JSON" }, 400); }

        const code = body && body.code;
        if (typeof code !== "string" || !code.trim()) return json({ error: "Source code is empty" }, 400);
        if (new TextEncoder().encode(code).byteLength > MAX_CODE_BYTES) return json({ error: "Code exceeds the 50 KB limit" }, 413);

        const boardId = normalizeBoardId(body || {});
        const registry = await getBoardRegistry(env);
        const board = registry.boards.find(item => item.id === boardId);
        if (!board) return json({ error: "Unsupported board_id", board_id: boardId, supported_boards: registry.boards.map(item => item.id) }, 400);

        const requestId = crypto.randomUUID();
        const dispatch = await github(`/repos/${OWNER}/${REPO}/actions/workflows/${WORKFLOW}/dispatches`, env, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ref: "main", inputs: { board_id: boardId, sketch: code, request_id: requestId } })
        });
        if (dispatch.status !== 204) {
          const detail = (await dispatch.text()).slice(0, 1500);
          return json({ error: "GitHub could not start the build", detail }, 502);
        }
        return json({ success: true, status: "queued", request_id: requestId, board_id: boardId, board_name: board.name }, 202);
      }

      if (url.pathname === "/status" && request.method === "GET") {
        const requestId = url.searchParams.get("request_id") || "";
        if (!validRequestId(requestId)) return json({ error: "Invalid request_id" }, 400);
        const run = await findRun(requestId, env);
        if (!run) return json({ success: true, status: "queued", request_id: requestId }, 202);
        return json({
          success: run.conclusion === "success", request_id: requestId, board_id: boardIdFromRun(run),
          run_id: run.id, status: run.status, conclusion: run.conclusion, html_url: run.html_url
        }, run.status === "completed" ? 200 : 202);
      }

      if (url.pathname === "/firmware" && request.method === "GET") {
        const requestId = url.searchParams.get("request_id") || "";
        if (!validRequestId(requestId)) return json({ error: "Invalid request_id" }, 400);
        const run = await findRun(requestId, env);
        if (!run) return json({ error: "Build not found yet" }, 404);
        if (run.status !== "completed") return json({ error: "Build is still running", status: run.status }, 409);
        if (run.conclusion !== "success") return json({ error: "Compilation failed", conclusion: run.conclusion }, 422);

        const boardId = boardIdFromRun(run);
        if (!boardId) return json({ error: "Could not identify board for this build" }, 500);
        const artifactResponse = await github(`/repos/${OWNER}/${REPO}/actions/runs/${run.id}/artifacts`, env);
        if (!artifactResponse.ok) return json({ error: "Could not retrieve build artifacts" }, 502);
        const artifactData = await artifactResponse.json();
        const artifact = (artifactData.artifacts || []).find(item => item.name === `CodeCraft-${boardId}-${requestId}` && !item.expired);
        if (!artifact) return json({ error: "Firmware artifact is missing or expired" }, 404);

        const zipResponse = await github(`/repos/${OWNER}/${REPO}/actions/artifacts/${artifact.id}/zip`, env, { headers: { "Accept": "application/vnd.github+json" } });
        if (!zipResponse.ok) return json({ error: "Firmware artifact download failed" }, 502);
        return new Response(zipResponse.body, { status: 200, headers: {
          "Content-Type": "application/zip",
          "Content-Disposition": `attachment; filename="CodeCraft-${boardId}-${requestId}.zip"`,
          "Cache-Control": "no-store",
          "Access-Control-Allow-Origin": "*"
        }});
      }

      return json({ error: "Route not found" }, 404);
    } catch (error) {
      return json({ error: error?.message || "Gateway error" }, 500);
    }
  }
};
