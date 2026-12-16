// Playwright helpers for driving the verify-parking instance like a user.
// Import from a drive script:  import { open, login, shot, EVIDENCE } from './lib.mjs'
import { mkdirSync, readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const REPO = resolve(here, '../../../..')
const { chromium } = await import(`${REPO}/frontend/node_modules/playwright/index.mjs`)

const today = new Date().toISOString().slice(0, 10)
// Ports of the running instance, as bin/up.sh recorded them ($STATE/ports).
const STATE = process.env.VERIFY_PARKING_STATE || `/tmp/verify-parking-${process.getuid()}`
const ports = {}
try {
  for (const line of readFileSync(`${STATE}/ports`, 'utf8').split('\n')) {
    const [k, v] = line.split('=')
    if (k && v) ports[k] = v.trim()
  }
} catch { /* no instance yet: defaults */ }
export const WEB = `http://localhost:${process.env.VERIFY_WEB_PORT || ports.WEB_PORT || 13000}`
export const API = `http://localhost:${process.env.VERIFY_API_PORT || ports.API_PORT || 18000}`
export const EVIDENCE = process.env.VERIFY_PARKING_EVIDENCE
  || `${process.env.HOME}/Downloads/verify-parking-${today}`
mkdirSync(EVIDENCE, { recursive: true })

/** New browser + page (1440x900, Indonesian locale, WIB). Close with `b.close()`. */
export async function open() {
  const b = await chromium.launch()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 }, locale: 'id-ID', timezoneId: 'Asia/Jakarta' })
  const p = await ctx.newPage()
  // Entry photos are <img src="/api/snapshots/..."> (same-origin in prod via nginx);
  // in dev the web server does not proxy /api, so send them to the API port.
  await p.route(`${WEB}/api/**`, (r) => r.continue({ url: r.request().url().replace(WEB, API) }))
  // Hide the Nuxt devtools overlay so it never covers buttons or screenshots.
  p.on('load', () => p.addStyleTag({ content: '#nuxt-devtools-container,#nuxt-devtools-anchor,nuxt-devtools-frame{display:none!important}' }).catch(() => {}))
  return { b, p }
}

/** Log in through the real login form. Seeded users: admin/admin123, operator/operator123. */
export async function login(p, username = 'admin', password = 'admin123') {
  await p.goto(`${WEB}/login`, { waitUntil: 'networkidle' })
  await p.getByPlaceholder('Masukkan username').fill(username)
  await p.getByPlaceholder('Masukkan password').fill(password)
  await p.locator('button[type=submit]').click()
  await p.waitForURL((u) => !u.pathname.startsWith('/login'), { timeout: 20000 })
}

/** Full-page screenshot into the evidence dir; returns the path. */
export async function shot(p, name) {
  const path = `${EVIDENCE}/${name}.png`
  await p.screenshot({ path, fullPage: true })
  console.log(`evidence: ${path}`)
  return path
}

/**
 * Wait for a toast (vue-sonner) whose text matches `re`; returns its text, or '' after `ms`.
 * Match on content: earlier toasts can still be on screen, so "the last toast" lies.
 */
export async function toastText(p, re = /./, ms = 8000) {
  const t = p.locator('[data-sonner-toast]').filter({ hasText: re }).last()
  try { await t.waitFor({ timeout: ms }); return (await t.innerText()).trim() } catch { return '' }
}
