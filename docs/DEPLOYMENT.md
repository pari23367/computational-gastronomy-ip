# Deployment

Status: **not deployed.** The local application is complete and the
constraints below were researched against Vercel's own documentation, but no
deployment has been attempted. Nothing here should be read as verified in
production.

---

## The problem in one line

This is a Python backend that reads ~12.6 MB of Parquet files and holds them
in memory. Vercel is built for stateless functions with a read-only
filesystem. That mismatch is the whole deployment question.

## Constraints that actually bite

| Vercel constraint | Consequence here |
|---|---|
| Read-only filesystem; only `/tmp` is writable, and it is ephemeral | Category files must ship **inside the deployment bundle**. Nothing can be fetched or written at request time. |
| Python functions up to 500 MB uncompressed | pandas + pyarrow + 12.6 MB of Parquet should fit, but this is untested and pyarrow is large. |
| Hobby functions up to 300 s | Fine. Lookup is ~1–2 s; ranking is milliseconds. |
| Cold starts | Loading a 5 MB Parquet per cold start adds latency. The current `lru_cache` only helps a warm instance. |
| Secrets via environment variables | `GROQ_API_KEY` goes in Vercel's env settings, never in the repo or client code. |
| Browsers cannot set `User-Agent` | OFF asks for a descriptive one, so product lookups must stay server-side. They already are. |

Sources: [Vercel Functions Limits](https://vercel.com/docs/functions/limitations),
[Hobby plan](https://vercel.com/docs/plans/hobby),
[Runtimes](https://vercel.com/docs/functions/runtimes).

Several third-party posts claim a 10 s timeout and 50 MB limit. Those
contradict Vercel's current docs; confirm in the dashboard before relying on
either number.

---

## Recommended approach

**Option A — Vercel for everything (simplest, some risk).**

```
api/index.py          ->  wraps src/api.py as the serverless entrypoint
data/categories/*.parquet  ->  committed and bundled
web/                  ->  served as static files
```

Work required:

1. Add `vercel.json` routing `/api/*` to the Python function and everything
   else to `web/`.
2. Commit the Parquet files (currently gitignored). 12.6 MB is acceptable in
   git; a much larger set would not be.
3. Replace `lru_cache` with lazy per-request loading of only the requested
   category, to keep cold-start memory down.
4. Set `GROQ_API_KEY` in Vercel environment variables (optional — the app
   works without it).
5. Restrict CORS to the deployed origin instead of `*`.

**Option B — split hosting (lower risk).** Frontend on Vercel, Python backend
on a platform with a normal filesystem and persistent process (Render, Fly,
Railway). Avoids the bundle-size and cold-start questions entirely. Costs an
extra service and needs CORS configured.

I would attempt **A** first and fall back to **B** if the bundle or cold
starts misbehave, because A keeps everything in one place for a demo.

---

## Before any public deployment

- **Rate limiting.** `/api/product` proxies Open Food Facts. Public traffic
  could get the project's User-Agent blocked. Add a per-IP limit and cache
  lookups by barcode.
- **Groq limits are shared.** The free tier allows ~8,000 tokens/minute
  across *all* visitors. The parser fallback needs a per-IP cap and a global
  daily ceiling, or one user can exhaust it for everyone.
- **CORS.** Currently `allow_origins=["*"]`, correct for local development
  and wrong for production.
- **The disclaimer must stay visible.** A public app giving health-flavoured
  verdicts on crowdsourced data with known errors needs its "research
  prototype, not medical advice" banner, and the data-quality warnings should
  not be hidden to make the UI tidier.

## Camera scanning

Not implemented. It needs a JS barcode library (e.g. ZXing or
`BarcodeDetector` where supported) and HTTPS, which Vercel provides. The
backend needs no change — it already takes a barcode string. Manual entry
must remain, since camera support varies by browser and permissions can be
denied.
