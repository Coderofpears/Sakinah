// Cloudflare Worker: sakinah-router
// Route: sakinah.clankerresearch.org/*
//
// Tries the Pi first and passes healthy responses through. When the Pi is
// unreachable or returns a server error, non-API paths are served from the
// Netlify static SPA and API paths get a clean JSON 503. The DNS record under
// the route stays a proxied CNAME to Netlify, so the route's failure mode is
// set to "fail open" (a Worker failure still reaches the static site).
//
// Deploy: Cloudflare dashboard -> Workers & Pages -> sakinah-router ->
// Edit code, replace the contents with this file, Deploy. Keep the route
// sakinah.clankerresearch.org/* attached under Domains.

const PI_ORIGIN = "https://pisakinah.clankerresearch.org";
const NETLIFY_ORIGIN = "https://guileless-sunflower-493305.netlify.app";

// Page loads fail over quickly; writes, media, and AI need time to finish.
const PI_STATIC_TIMEOUT_MS = 2500;
const PI_READ_TIMEOUT_MS = 10000;
const PI_STREAM_TIMEOUT_MS = 30000;
const PI_AI_TIMEOUT_MS = 90000;

function piTimeout(url, method) {
  if (method !== "GET" && method !== "HEAD") return PI_STREAM_TIMEOUT_MS;
  if (url.pathname.startsWith("/ai/")) return PI_AI_TIMEOUT_MS;
  if (url.pathname.startsWith("/api/")) return PI_READ_TIMEOUT_MS;
  if (url.pathname.startsWith("/media/")) return PI_STREAM_TIMEOUT_MS;
  return PI_STATIC_TIMEOUT_MS;
}

async function forward(request, origin) {
  const target = new URL(request.url);
  const init = {
    method: request.method,
    headers: request.headers,
    redirect: "manual",
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = request.body;
  }
  return fetch(origin + target.pathname + target.search, init);
}

export default {
  async fetch(request) {
    const url = new URL(request.url);
    const isApi = url.pathname.startsWith("/api/") || url.pathname.startsWith("/ai/");
    const timeoutMs = piTimeout(url, request.method);

    try {
      const pi = await Promise.race([
        forward(request, PI_ORIGIN),
        new Promise((_, reject) =>
          setTimeout(() => reject(new Error("pi timeout")), timeoutMs)),
      ]);
      if (pi.status < 500 && pi.status !== 530) {
        const out = new Response(pi.body, pi);
        out.headers.set("x-sakinah-node", "primary");
        return out;
      }
    } catch (err) {
      // Fall through to the Netlify static site.
    }

    if (isApi) {
      return new Response(
        JSON.stringify({
          error: "Sakinah is briefly unavailable. Please try again in a moment.",
          retry_after: 30,
        }),
        {
          status: 503,
          headers: {
            "content-type": "application/json; charset=utf-8",
            "cache-control": "no-store",
            "retry-after": "30",
            "x-sakinah-node": "fallback",
          },
        },
      );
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
