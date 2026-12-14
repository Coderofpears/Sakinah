// Cloudflare Worker: sakinah-router
// Route: sakinah.clankerresearch.org/*
//
// API and AI requests go straight to the Supabase Edge Function, so they do
// not depend on the Pi being online. Page and media requests still try the Pi
// first and fall back to Netlify's static copy. The route's failure mode stays
// "fail open": if the Worker itself fails, the request reaches Netlify, whose
// _redirects send /api/* and /ai/* to the same Supabase function.
//
// Deploy: Cloudflare dashboard -> Workers & Pages -> sakinah-router ->
// Edit code, replace the contents with this file, Deploy. Keep the route
// sakinah.clankerresearch.org/* attached under Domains.

const PI_ORIGIN = "https://pisakinah.clankerresearch.org";
const NETLIFY_ORIGIN = "https://guileless-sunflower-493305.netlify.app";
const API_ORIGIN =
  "https://tsftbkwvgqswvzbbummx.supabase.co/functions/v1/sakinah-api";

// Page loads fail over quickly; media needs time to stream.
const PI_STATIC_TIMEOUT_MS = 2500;
const PI_STREAM_TIMEOUT_MS = 30000;

// The Edge Function answers reads in about a second. AI reviews may take up
// to 90 seconds, and writes wait on the same pool, so allow the full window.
const API_TIMEOUT_MS = 90000;

function isApiPath(pathname) {
  return pathname === "/api" ||
    pathname.startsWith("/api/") ||
    pathname === "/ai" ||
    pathname.startsWith("/ai/");
}

function mediaTimeout(pathname, method) {
  if (method !== "GET" && method !== "HEAD") return PI_STREAM_TIMEOUT_MS;
  if (pathname.startsWith("/media/")) return PI_STREAM_TIMEOUT_MS;
  return PI_STATIC_TIMEOUT_MS;
}

async function forward(request, origin, timeoutMs = 0) {
  const target = new URL(request.url);
  const init = {
    method: request.method,
    headers: request.headers,
    redirect: "manual",
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = request.body;
  }
  if (timeoutMs > 0) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    init.signal = controller.signal;
    try {
      return await fetch(origin + target.pathname + target.search, init);
    } finally {
      clearTimeout(timer);
    }
  }
  return fetch(origin + target.pathname + target.search, init);
}

function apiUnavailable() {
  return new Response(
    JSON.stringify({
      error: "Sakinah is briefly unavailable. Please try again in a moment.",
      retry_after: 15,
    }),
    {
      status: 503,
      headers: {
        "content-type": "application/json; charset=utf-8",
        "cache-control": "no-store",
        "retry-after": "15",
        "x-sakinah-node": "supabase",
      },
    },
  );
}

export default {
  async fetch(request) {
    const url = new URL(request.url);

    if (isApiPath(url.pathname)) {
      try {
        const api = await forward(request, API_ORIGIN, API_TIMEOUT_MS);
        const out = new Response(api.body, api);
        out.headers.set("x-sakinah-node", "supabase");
        return out;
      } catch (err) {
        return apiUnavailable();
      }
    }

    const timeoutMs = mediaTimeout(url.pathname, request.method);
    try {
      const pi = await forward(request, PI_ORIGIN, timeoutMs);
      if (pi.status < 500 && pi.status !== 530) {
        const out = new Response(pi.body, pi);
        out.headers.set("x-sakinah-node", "primary");
        return out;
      }
    } catch (err) {
      // Fall through to the Netlify static site.
    }

    try {
      const fb = await forward(request, NETLIFY_ORIGIN);
      const out = new Response(fb.body, fb);
      out.headers.set("x-sakinah-node", "fallback");
      return out;
    } catch (err) {
      return Response.redirect(NETLIFY_ORIGIN + url.pathname + url.search, 302);
    }
  },
};
