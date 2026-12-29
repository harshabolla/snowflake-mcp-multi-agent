/**
 * server.js — Azure App Service (Linux, Node) host for the built SPA.
 *
 * Two jobs:
 *   1. Serve ./dist as a static SPA — unknown paths fall through to
 *      index.html so react-router owns client-side routing.
 *   2. Reverse-proxy /api/* to BACKEND_URL, streaming both directions.
 *      Streaming (not buffering) is what makes the pipeline SSE endpoint
 *      /api/submissions/:id/status and large multipart PDF uploads work.
 *
 * This replaces nginx from the Docker setup. It exists because
 * services/api.js uses a relative BASE of '/api', so the frontend host has
 * to forward those calls to the separate backend App Service itself.
 *
 * Zero npm dependencies — Node's http/https/fs/path only — so package.json
 * needs no new entries and App Service needs no build step.
 */

const http = require('http')
const https = require('https')
const fs = require('fs')
const path = require('path')
const { URL } = require('url')

const PORT = process.env.PORT || 8080
const BACKEND_URL = process.env.BACKEND_URL
const DIST = path.join(__dirname, 'dist')

if (!BACKEND_URL) {
  console.error('FATAL: BACKEND_URL app setting is not set — /api calls cannot be routed.')
  process.exit(1)
}

const target = new URL(BACKEND_URL)
const client = target.protocol === 'https:' ? https : http
const targetPort = target.port || (target.protocol === 'https:' ? 443 : 80)

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.pdf': 'application/pdf',
  '.map': 'application/json; charset=utf-8',
}

// ── /api/* → backend App Service ────────────────────────────────────────────

function proxy(req, res) {
  const headers = { ...req.headers }

  // App Service's front door routes by Host header, so it must name the
  // backend site, not this one.
  headers.host = target.host
  // Forward raw bytes: if the backend gzips, SSE frames get buffered until
  // the compression window fills and live progress stops streaming.
  delete headers['accept-encoding']
  delete headers.connection

  const upstream = client.request(
    {
      protocol: target.protocol,
      hostname: target.hostname,
      port: targetPort,
      method: req.method,
      path: req.url,
      headers,
      servername: target.hostname, // SNI — required for https App Service hosts
    },
    (up) => {
      const outHeaders = { ...up.headers }
      // Node manages framing itself; copying these conflicts with it.
      delete outHeaders['transfer-encoding']
      delete outHeaders.connection

      res.writeHead(up.statusCode, outHeaders)
      // SSE: get headers onto the wire before the first event arrives,
      // otherwise EventSource sits in "connecting" until the first flush.
      if (typeof res.flushHeaders === 'function') res.flushHeaders()

      up.pipe(res)
      up.on('error', () => res.destroy())
    }
  )

  // The full-pipeline call and the SSE stream both run far longer than
  // Node's defaults would tolerate.
  upstream.setTimeout(3600_000)

  upstream.on('error', (err) => {
    console.error(`proxy error ${req.method} ${req.url}: ${err.message}`)
    if (!res.headersSent) {
      res.writeHead(502, { 'content-type': 'application/json; charset=utf-8' })
      res.end(JSON.stringify({ detail: `Upstream unavailable: ${err.message}` }))
    } else {
      res.destroy()
    }
  })

  // Client navigated away mid-stream — tear down the upstream leg too,
  // or abandoned SSE connections accumulate against the backend.
  req.on('aborted', () => upstream.destroy())
  res.on('close', () => upstream.destroy())

  req.pipe(upstream)
}

// ── Everything else → static dist/ with SPA fallback ────────────────────────

function send404(res) {
  res.writeHead(404, { 'content-type': 'text/plain; charset=utf-8' })
  res.end('Not found')
}

function serveStatic(req, res) {
  let urlPath
  try {
    urlPath = decodeURIComponent(new URL(req.url, 'http://localhost').pathname)
  } catch {
    return send404(res)
  }

  let file = path.join(DIST, urlPath)
  // path.join normalises '..', so this check blocks directory traversal.
  if (file !== DIST && !file.startsWith(DIST + path.sep)) return send404(res)

  fs.stat(file, (err, stat) => {
    // Missing file or a directory means it's a client-side route.
    if (err || stat.isDirectory()) file = path.join(DIST, 'index.html')

    fs.readFile(file, (readErr, buf) => {
      if (readErr) return send404(res)

      const isIndex = path.basename(file) === 'index.html'
      res.writeHead(200, {
        'content-type': MIME[path.extname(file).toLowerCase()] || 'application/octet-stream',
        // Vite content-hashes asset filenames, so they're safe to cache
        // forever. index.html must never be cached or deploys don't take.
        'cache-control': isIndex
          ? 'no-cache, no-store, must-revalidate'
          : 'public, max-age=31536000, immutable',
      })
      res.end(buf)
    })
  })
}

// ── Server ──────────────────────────────────────────────────────────────────

const server = http.createServer((req, res) => {
  if (req.url.startsWith('/api/') || req.url === '/api') return proxy(req, res)
  serveStatic(req, res)
})

// Node 18+ defaults would cut long uploads and held-open SSE connections.
server.requestTimeout = 0
server.headersTimeout = 0
server.timeout = 0
server.keepAliveTimeout = 620_000

server.listen(PORT, () => {
  console.log(`SPA listening on :${PORT}`)
  console.log(`  /api/*  ->  ${target.origin}`)
  console.log(`  static  ->  ${DIST}`)
})
