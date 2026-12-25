# Paytm Money read-only holdings sync — setup (one-time)

**Goal:** pull your Paytm Money holdings (qty + avg) automatically into `holdings.json`
so you don't hand-type them. **Read-only** — `sync_paytm.py` can NEVER place/modify an
order (Rule #57). Broker is the holdings authority (Rule #66); you confirm before anything
local changes.

> ⚠️ The "Create app" step MUST be done in **your own normal Chrome** — Paytm's Akamai
> bot-protection blocks automated browsers on the create step (this is why earlier attempts
> showed "Oops, something went wrong"). It is NOT a field error.

---

## STEP 1 — Create the API app (your Chrome, ~5 min)

1. Go to **https://developer.paytmmoney.com** → log in with your Paytm Money account.
2. **Create App**. If you see "Oops, something went wrong" → just **refresh / Try Again**
   (a backend endpoint 404s intermittently; refresh fixes it — the form itself is fine).
3. Fill exactly:
   - **App Name:** `portfoliosync`
   - **Product Type:** `Market Analytics Tool`
   - **Redirect URL:** `http://127.0.0.1`  ← must be `http`, NOT `https` (https = "Invalid URL")
   - **Postback URL:** leave blank
   - **Primary IP / Secondary IP:** your current public IP in both (find it: open
     https://api.ipify.org or google "what is my ip"). The IP whitelist is **editable later**,
     so home-vs-office change is fine — just update it when it changes.
   - **Description:** `personal read-only portfolio sync`
   - **APIs:** leave defaults (Trading API + Live Broadcast API — both FREE; Trading API
     is what gives read access to holdings/positions/funds). Publisher API not needed.
4. **Create.** You'll get an **API Key** and **API Secret**. Copy both.

If it still fails after several real-browser retries → it's an account-level onboarding issue:
email **openapi.care@paytmmoney.com**: "create-app POST to /merchant/v1/onboard fails;
/merchant/v1/apps returns 404; please enable Open API onboarding for my account" + a screenshot.

---

## STEP 2 — Put the credentials locally (never in chat)

1. In the repo root, copy `.paytm_secrets.example.json` → **`.paytm_secrets.json`**.
2. Paste your **API Key** and **API Secret** into it. Save.
   (This file is gitignored — it never leaves your laptop, never gets committed.)

---

## STEP 3 — Run the sync (daily, ~30 sec)

```
python engines/data/sync_paytm.py
```

- It prints a **login URL** → open it in your browser, log in (OTP).
- Paytm redirects to `http://127.0.0.1/?requestToken=XXXX` (the page won't load — that's fine).
- **Copy the `requestToken` value** from that URL and paste it back into the terminal.
- It fetches your holdings and shows a **diff** vs `holdings.json` (new / mismatch / missing).

To also write the NEW broker holdings into `holdings.json`:
```
python engines/data/sync_paytm.py --apply
```
(Mismatches and "in local but not at broker" rows are only **reported** — you fix those in
the `/portfolio` page yourself, so your buy_date/GTT notes and other brokers' lots aren't
clobbered.)

The access token is cached for the day; re-login only when it expires.

---

**Privacy:** API Key/Secret + token live only in `.paytm_secrets.json` on your laptop
(gitignored). Nothing is uploaded anywhere. No order capability exists in this code.
