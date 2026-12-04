# Compliance notes (checked 4 Dec 2026)

This is a summary to help you stay inside the rules. It is not legal advice.
Platform terms change, so re-read the linked pages every few months.

## What this tool deliberately does NOT do

- No browser automation, Selenium/Playwright, headless login, cookie reuse or
  "private" mobile APIs. LinkedIn's User Agreement (8.2), Meta's Terms and
  YouTube's Terms all forbid bots and scraping. Doing it gets accounts banned.
- No stored passwords. Only OAuth tokens that you granted, kept in `.secrets/`
  (git-ignored).
- No posting to anyone else's account, no bulk or scheduled mass posting, no
  engagement automation (likes, comments, follows, DMs).
- No duplicate posting. `.published.json` stops a reel from going out twice
  unless you pass `--force`.

---

## 1. YouTube (Shorts) – YouTube Data API v3

| Rule | What it means for you | How the tool handles it |
|---|---|---|
| **Unaudited projects upload as private only** | API projects created after 28 Jul 2020 have every `videos.insert` upload locked to **private** until the project passes the YouTube API Services compliance audit. | Warns after upload if YouTube downgraded privacy. Apply for the audit (free) via the *YouTube API Services – Audit and Quota Extension* form. Until approved, open YouTube Studio and switch each video to Public by hand (one click). |
| **Quota** | Default 10,000 units/day. One upload costs about 1,600 units, so about **6 uploads a day**. | Clear error message when the quota runs out. |
| **OAuth app in "Testing" = 7-day tokens** | Refresh tokens issued while the consent screen is in *Testing* die after 7 days. | Publish the consent screen to *In production*. For your own account you can skip Google verification and click through the "unverified app" warning. Then re-run `auth youtube`. |
| **Shorts classification** | No API flag. A **vertical or square** video **≤ 3 min** becomes a Short automatically. | `check` tells you if it will NOT be a Short. |
| **Copyright on Shorts > 1 min** | A Short over 1 minute with *any* active copyright claim is **blocked worldwide**. | Warning on every Short over 60 s. |
| **Made for kids (COPPA)** | You must declare the audience. | `made_for_kids` is required in post.yaml and sent as `selfDeclaredMadeForKids`. |
| **Altered / synthetic content** | Realistic AI or altered content must be disclosed. | `ai_generated: true` sets `containsSyntheticMedia` and adds a visible label. |
| **Title/description limits** | Title ≤ 100 chars, description ≤ 5,000 bytes, no `<` or `>`. | Validated before upload. |
| **Reused content** | Reposting the same reel is fine for **your own original** content. Re-uploading other people's clips risks YPP "reused content" demonetisation. | `rights_confirmed` gate. |

Policies: YouTube API Services Terms of Service and Developer Policies,
Community Guidelines, Shorts help page "Understand three-minute YouTube Shorts".

---

## 2. LinkedIn – Videos API + Posts API

| Rule | What it means for you | How the tool handles it |
|---|---|---|
| **Personal profile only (self-serve)** | Add the products *Share on LinkedIn* (`w_member_social`) and *Sign In with LinkedIn using OpenID Connect* to your app. | Uses exactly those scopes. |
| **Company Page needs approval** | Posting as a Company Page needs the **Community Management API**: a separate application, a registered legal entity, and its own dedicated app. | Not implemented. Add it later if you get approved. |
| **60-day tokens, no refresh** | Self-serve apps get no refresh token. | `status` shows days left. Re-run `auth linkedin` every ~2 months. |
| **API versioning** | Every call needs a `LinkedIn-Version: YYYYMM` header. Each version lives ≥ 12 months, then is sunset. | Pinned in `.env` (`LINKEDIN_API_VERSION`). Bump once a year. |
| **Video limits (organic)** | 3 s – 15 min, 75 KB – 5 GB, MP4 (H.264). | Validated by `check`. |
| **Commentary format** | Max 3,000 chars. "Little text" format: `( ) [ ] { } < > @ # * _ ~ \|` must be escaped. | Auto-escaped, and #hashtags are converted to real LinkedIn hashtags. |
| **No automation/scraping** | User Agreement 8.2 and the API Terms of Use forbid bots, scraping and browser automation. | API only. |
| **Professional Community Policies** | Content must be professional, not misleading. LinkedIn also labels AI content (C2PA). | AI label added to the caption when `ai_generated: true`. |

---

## 3. Facebook – Graph API (Reels Publishing API)

| Rule | What it means for you | How the tool handles it |
|---|---|---|
| **Pages only, not profiles** | The Graph API **cannot** post to a personal profile (removed in 2018). You need a **Facebook Page** (free to create). | Auth step lists your Pages. |
| **Permissions** | `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`. Your user needs the CREATE_CONTENT task on the Page. | Checked during `auth facebook`. |
| **App Review** | Not needed while you only post to Pages *you* manage with an app *you* own (Development mode / standard access). Needed if other people's Pages use your app. | Keep the app in Development mode, used by you only. |
| **Reels limits** | 3–90 s, 9:16, ≥ 540×960 (1080×1920 recommended), 24–60 fps, H.264/H.265, AAC. | Validated. Longer or horizontal videos fall back to a normal Page video. |
| **Rate limit** | Max **30 API-published reels per Page per 24 h**. | Duplicate guard. Retries respect `Retry-After`. |
| **Music** | Reels published through the API **cannot** use Meta's in-app music library. Use your own or licensed audio. | `rights_confirmed` gate. |
| **API versions** | Graph API versions retire about 2 years after release (v21 retires 21 Jan 2027). | Pinned `META_GRAPH_VERSION=v26.0`. |
| **Meta Platform Terms / Developer Policies** | Don't sell or share platform data, keep tokens secure, delete data when asked. | Stores only Page id, name and token locally. |
| **AI labels** | Meta asks creators to label photorealistic AI video. | Visible caption label. Turn on Meta's "AI info" toggle by hand if you want the native label. |

---

## 4. Cross-platform: the biggest real risk is MUSIC

When you add a trending song from **Instagram's music library**, Meta licenses
it **for Instagram/Facebook in-app use only**. The license does not cover:

- YouTube: Content ID claim, and the Short is blocked worldwide if it is over 1 minute.
- LinkedIn: copyright takedown.
- Facebook *via the API*: the reel can be muted or blocked.

**Rule of thumb:** export the reel from your editor **without** Instagram
music, or with royalty-free or licensed audio (YouTube Audio Library, Epidemic,
Artlist, your own voice). Also export the original file. Never re-upload the
Instagram download, which has a watermark and lower quality.

## 5. India-specific (if you post from India)

- **IT (Intermediary Guidelines) Amendment Rules, 2026** (notified 10 Feb 2026,
  in force 20 Feb 2026): "synthetically generated information" (realistic
  AI-made or AI-altered audio or video) must be **prominently labelled**.
  Platforms must collect user declarations. As the uploader, you declare it.
  This tool's `ai_generated` flag does both: the YouTube flag plus a caption label.
- **Copyright Act, 1957**: the music and footage points above apply.
- **ASCI influencer guidelines**: paid or gifted promotion must carry a clear
  disclosure (#ad, #sponsored, "Paid partnership") **in the caption on every
  platform**, not only Instagram. Put it in `caption`.
- **DPDP Act 2023**: this tool stores only your own tokens on your machine.
  Don't add features that collect viewers' personal data without reading it.

## 6. Checklist before each `publish`

- [ ] Original export, not an Instagram download
- [ ] Audio is mine or licensed for **all** platforms → `rights_confirmed: true`
- [ ] AI or altered realistic content? → `ai_generated: true`
- [ ] Made for kids answered
- [ ] Sponsored? Disclosure is in the caption
- [ ] `python -m publisher check reels/<folder>` shows no ✗
