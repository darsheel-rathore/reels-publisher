# One-time setup (about 30–45 min in total)

First, for everyone:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Install FFmpeg so `check` can read video length and size (`winget install Gyan.FFmpeg`).

---

## YouTube

1. https://console.cloud.google.com → create a project (e.g. `reels-publisher`).
2. **APIs & Services → Library** → enable **YouTube Data API v3**.
3. **APIs & Services → OAuth consent screen** (Google Auth Platform):
   - User type **External**, app name, your email.
   - Scopes: add `.../auth/youtube.upload`.
   - Test users: add your Google account.
   - Then **Audience → Publish app** (switch to *In production*). Without this,
     tokens expire every 7 days. For a personal app you can skip verification.
     You will see an "unverified app" warning once, and can click *Advanced → Go to app*.
4. **Credentials → Create credentials → OAuth client ID → Desktop app** →
   download the JSON to `.secrets/youtube_client_secret.json`.
5. `python -m publisher auth youtube` → a browser opens → pick the channel → allow.
6. **Make uploads public:** new API projects upload as *private* until audited.
   Fill in the *YouTube API Services – Audit and Quota Extension Form*
   (support.google.com/youtube/contact/yt_api_form). Describe it honestly:
   "personal tool that uploads my own videos to my own channel". Until it's
   approved, set each video to Public in YouTube Studio.

## LinkedIn (personal profile)

1. https://www.linkedin.com/developers/apps → **Create app**. It needs a
   LinkedIn Company Page to associate with. Create a free one if you have none.
   This does **not** mean posting goes to the Page.
2. **Products** tab → request **Share on LinkedIn** and **Sign In with
   LinkedIn using OpenID Connect**. Both are instant.
3. **Auth** tab → copy Client ID and Client Secret into `.env` → add the redirect URL
   `http://localhost:8765/callback`.
4. `python -m publisher auth linkedin` → approve in the browser.
5. Re-run step 4 every ~60 days. `python -m publisher status` shows days left.

## Facebook Page

1. You need a **Facebook Page** (Profile menu → Pages → Create). The API cannot
   post to a personal profile.
2. https://developers.facebook.com/apps → **Create app** → use case
   *"Manage everything on your Page"* (or type *Business*). Keep it in **Development** mode.
3. **App settings → Basic** → copy App ID and App Secret into `.env`.
4. `python -m publisher auth facebook` → follow the printed steps (Graph API
   Explorer → pick your app → add `pages_show_list`, `pages_read_engagement`,
   `pages_manage_posts` → Generate token → paste it). The tool swaps it for a
   long-lived **Page token** that doesn't expire, unless you change your password
   or remove the app.

## Check everything

```powershell
python -m publisher status
```
