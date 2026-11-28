/**
 * Cloudflare Worker: monitor new public, non-fork repositories from moxuan1121
 * and fork them to xiaofeifei996.
 *
 * Required bindings:
 *   Secret GITHUB_TOKEN: fine-grained PAT for xiaofeifei996
 *   KV namespace binding STATE
 *
 * Cron trigger: */* * * * *  (every minute)
 */

const API = "https://api.github.com";
const SOURCE_OWNER = "moxuan1121";
const TARGET_OWNER = "xiaofeifei996";
const STATE_KEY = "auto-fork-state-v1";

function headers(token) {
  return {
    "Accept": "application/vnd.github+json",
    "Authorization": `Bearer ${token}`,
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "github-auto-fork-cloudflare-worker",
  };
}

async function gh(url, token, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: { ...headers(token), ...(options.headers || {}) },
  });
  const body = await response.text();
  let data = {};
  try { data = body ? JSON.parse(body) : {}; }
  catch { data = { message: body }; }
  return { status: response.status, data };
}

async function listRepositories(token) {
  const all = [];
  for (let page = 1; page <= 100; page++) {
    const { status, data } = await gh(
      `${API}/users/${SOURCE_OWNER}/repos?type=owner&sort=created&direction=desc&per_page=100&page=${page}`,
      token
    );
    if (status !== 200) {
      throw new Error(`Repository listing failed (HTTP ${status}): ${JSON.stringify(data)}`);
    }
    if (!Array.isArray(data) || data.length === 0) break;
    all.push(...data);
    if (data.length < 100) break;
  }
  return all.filter(repo =>
    repo.owner?.login?.toLowerCase() === SOURCE_OWNER.toLowerCase() &&
    repo.visibility === "public" &&
    !repo.private &&
    !repo.fork
  );
}

async function forkRepository(repo, token) {
  const endpoint = `${API}/repos/${SOURCE_OWNER}/${encodeURIComponent(repo.name)}/forks`;
  const { status, data } = await gh(endpoint, token, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  if (status === 202) return { ok: true, message: "Fork request accepted" };

  if (status === 422) {
    const check = await gh(
      `${API}/repos/${TARGET_OWNER}/${encodeURIComponent(repo.name)}`,
      token
    );
    if (check.status === 200 && check.data.fork) {
      return { ok: true, message: "Already forked" };
    }
  }
  return { ok: false, message: `HTTP ${status}: ${JSON.stringify(data)}` };
}

async function run(env) {
  if (!env.GITHUB_TOKEN) throw new Error("Missing Worker secret GITHUB_TOKEN");
  if (!env.STATE) throw new Error("Missing KV binding STATE");

  const me = await gh(`${API}/user`, env.GITHUB_TOKEN);
  if (me.status !== 200) throw new Error(`Token validation failed: HTTP ${me.status}`);
  if (me.data.login?.toLowerCase() !== TARGET_OWNER.toLowerCase()) {
    throw new Error(`GITHUB_TOKEN belongs to @${me.data.login}; expected @${TARGET_OWNER}`);
  }

  const repos = await listRepositories(env.GITHUB_TOKEN);
  let state = await env.STATE.get(STATE_KEY, "json");

  // First run creates a baseline only. Existing repositories are never forked.
  if (!state) {
    state = {
      initialized_at: new Date().toISOString(),
      seen_repo_ids: repos.map(repo => String(repo.id)),
      forked_repo_ids: [],
      pending_ids: [],
    };
    await env.STATE.put(STATE_KEY, JSON.stringify(state));
    return { initialized: true, baseline_count: repos.length, forked: 0 };
  }

  const seen = new Set(state.seen_repo_ids || []);
  const forked = new Set(state.forked_repo_ids || []);
  const pending = new Set(state.pending_ids || []);
  const byId = new Map(repos.map(repo => [String(repo.id), repo]));
  const baseline = Date.parse(state.initialized_at);
  const candidates = new Map();

  for (const repo of repos) {
    const id = String(repo.id);
    if (!seen.has(id) && Date.parse(repo.created_at) > baseline && !forked.has(id)) {
      candidates.set(id, repo);
    }
  }
  for (const id of pending) {
    if (byId.has(id) && !forked.has(id)) candidates.set(id, byId.get(id));
  }

  let forkedNow = 0;
  const failures = [];
  const ordered = [...candidates.entries()].sort((a, b) =>
    Date.parse(a[1].created_at) - Date.parse(b[1].created_at)
  );

  for (const [id, repo] of ordered) {
    const result = await forkRepository(repo, env.GITHUB_TOKEN);
    if (result.ok) {
      forked.add(id);
      pending.delete(id);
      forkedNow++;
      console.log(`Forked ${SOURCE_OWNER}/${repo.name}: ${result.message}`);
    } else {
      pending.add(id);
      failures.push({ repository: repo.full_name, error: result.message });
      console.error(`Fork failed for ${repo.full_name}: ${result.message}`);
    }
  }

  for (const repo of repos) seen.add(String(repo.id));
  state.seen_repo_ids = [...seen];
  state.forked_repo_ids = [...forked];
  state.pending_ids = [...pending];
  state.last_checked_at = new Date().toISOString();
  await env.STATE.put(STATE_KEY, JSON.stringify(state));

  return { initialized: false, checked: repos.length, candidates: ordered.length, forked: forkedNow, failures };
}

export default {
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(run(env).then(result => {
      console.log("Scheduled monitor completed:", JSON.stringify(result));
    }).catch(error => {
      console.error("Scheduled monitor failed:", error.stack || String(error));
      throw error;
    }));
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/") {
      return Response.json({
        service: "github-auto-fork-cloudflare",
        source: SOURCE_OWNER,
        target: TARGET_OWNER,
        schedule: "every minute",
        status: "ready",
      });
    }
    return new Response("Not found", { status: 404 });
  },
};
