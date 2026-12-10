# NCDEX daily reports site

Runs automatically on weekdays via GitHub Actions, downloads the NCDEX PDFs, extracts every table and all text, and publishes `index.html` on GitHub Pages.

## Setup (10 minutes)
1. Create a GitHub repo and upload everything in this folder.
2. Edit `config/reports.json`: add one entry per NCDEX PDF report (see `_help` in that file).
3. Settings → Pages → Deploy from branch → `main` / root.
4. Actions → "Fetch NCDEX reports" → Run workflow (optionally enter a past date to backfill).
5. Your site: `https://<username>.github.io/<repo>/`

Schedule is in `.github/workflows/daily.yml` (Mon–Fri, 6:00 PM, 10:00 PM and 11:30 PM IST; already-saved reports are skipped). Exchange holidays simply produce no file.
