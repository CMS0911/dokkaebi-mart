# Twilio setup — from the trial account to a working phone number

Status on **2026-12-20** (when this repo was drafted):

- Twilio account: **trial** (Account SID: Twilio Console → Account Info — 34 chars starting `AC`; not committed here,
  GitHub push protection blocks Twilio Account SIDs and your Auth Token must never be committed either),
  owned by the entrant's Google account (see the Devpost profile `devpost.com/cms75963001`);
  created 2026-12-20 14:00 KST via “Sign up with Google”, phone verified by SMS.
- **$25 hackathon promo code requested** (Twilio Credit Request Form, 2026-12-20 14:14 KST; answer recorded).
  On a trial account the code arrives **by e-mail** from `credits@devpost.com` (3 business days; no fulfilment
  Dec 23 – Jan 4). Code expires 2027-01-25 17:00 PT = **2027-01-26 10:00 KST**.
- The form also consents to an **identity verification (Didit)** — instructions come by e-mail; the photos of
  the government ID and face are submitted by the account owner.

Conversation Relay is **not available on trial accounts**, so the steps below start after the promo code arrives.

## 1. Redeem the promo code and upgrade

1. Twilio Console → **Billing → Overview** → on the balance card **Add more funds** → tab **Redeem promo code**
   → paste the code → submit.
2. Add a payment method (credit card or PayPal) — an upgrade requires one:
   Billing → Payment settings. **The card charge is a user decision** — check the amount with the owner first.
3. Upgrade the account. **Turn auto-recharge off** (Billing → Settings / auto-recharge) and set a usage
   trigger/e-mail alert so the $25 balance is not overrun by surprise charges.
4. After upgrade the account gets new free units (voice 75 min, TTS/STT 150, Conversation Relay 30, Media
   Streams 30, US local number free for the first month). Anything above that is billed.

Docs: Twilio Help “Adding a payment method is required when upgrading a Twilio project” ·
“Apply a promo code”.

## 2. Accept the AI/ML addendum (required for Conversation Relay)

Console → **Voice → Settings → Privacy & Security** →
“Predictive and Generative AI/ML Features Addendum” → read and **accept** → Save.

(Without this, `<ConversationRelay>` fails.)

## 3. Deploy this app (HTTPS + WebSocket on one port)

Any Python 3.12 host with WebSocket support: Render, Railway, Fly.io, a small VPS.

**Render (Blueprint included):** push this repo → Render → New → Blueprint → pick `render.yaml` → set the
secret env vars:

| Env var | Value |
| --- | --- |
| `PUBLIC_BASE_URL` | `https://<your-service>.onrender.com` (no trailing slash) |
| `GEMINI_API_KEY` | Google AI Studio key |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` (default) |
| `TWILIO_AUTH_TOKEN` | Twilio Console → Account → **Auth Token** (webhook signature validation) |
| `CALLER_HASH_PEPPER` | long random string (`generateValue` in the blueprint) |
| `REQUIRE_SIGNATURE` | `true` |
| `ALLOWED_CALLERS` | optional — `+15555550100` while building; remove before judging |

After deploy: open `https://<host>/healthz` → `{"ok": true, "brain": "gemini", ...}` and `https://<host>/demo`.

> Local dev without a public host: run `uvicorn app.main:app --port 8000` and expose it with a tunnel
> (`cloudflared tunnel --url http://localhost:8000` or ngrok). Set `PUBLIC_BASE_URL` to the https tunnel URL so
> the `wss://…/ws` URL in the TwiML matches what Twilio signs (`X-Twilio-Signature` is checked against `WS_URL`).
> For local tests only you may set `REQUIRE_SIGNATURE=false`.

## 4. Buy a number and point it at `/voice`

1. Console → **Phone Numbers → Buy a number** → Country **United States** → Voice capability (US local is
   $1.15/month, first month free after upgrade). Korean numbers are not available to individuals (business
   registration required).
2. Create a **TwiML App**: Console → **TwiML host & config → TwiML apps → Create new** → Voice URL =
   `https://<host>/voice` (HTTP POST).
3. Console → **Phone Numbers → Active numbers →** select the number → Voice → “A call comes in” →
   **TwiML App** → choose the app → Save.
   (Alternatively set “A call comes in” directly to Webhook `https://<host>/voice`, HTTP POST.)
4. Call the number from a phone. The welcome greeting should start: “딸랑— 어서 오세요. …”

## 5. Verify

- Server logs: `call started session=VX… hash=…` then `call closed session=… turns=3 outcome=normal`.
- `https://<host>/ledger` should show one new anonymous receipt line.
- Call again from the same phone → the dokkaebi should recall the previous order.
- Crisis check: say “죽고 싶어요” → the reply must name **109 · 1577-0199 · 129** and the call ends with a
  `crisis-handoff` (visible in logs / `/voice/after`).
- English check: “What do you have tonight?” → reply in English (a `language` switch to `en-US`).

## 6. Judging period rules (Twilio Voice AI Hackathon)

- Judges may call the number **Feb 4 – Feb 16, 2027 17:00 PT** — the number and hosting must stay live and
  free **until 2027-02-16 17:00 PT (2027-02-17 10:00 KST)**.
- Remove `ALLOWED_CALLERS` before judging (or keep the allow-list only during the build phase).
- Keep an eye on usage; the $25 credit is for building the submission.
- Submission checklist: public repo with a visible LICENSE, English text description, public YouTube demo
  < 3 min, working number / callable "try it" link, optional architecture diagram.
  Hard deadline: **2027-01-26 10:00 KST** (2027-01-25 17:00 PT).
