# Multi-platform video uploader

Upload one video to YouTube, a Facebook Page and Instagram Reels with one command.

## Install

```
pip install -r requirements.txt
cp .env.example .env
```

## One-time setup

### YouTube
1. Go to Google Cloud Console and create a project.
2. Enable **YouTube Data API v3**.
3. Create **OAuth client ID** credentials (type: Desktop app) and download the JSON as `client_secret.json` into this folder.
4. Under OAuth consent screen, add your own Google account as a test user.
5. On first run a browser opens for you to log in; the token is saved to `youtube_token.json`.

Note: videos uploaded through unverified API projects may be locked to private until the project passes Google's audit. Request an audit if you want public uploads.

### Facebook and Instagram (Meta)
1. Go to developers.facebook.com and create an app (type: Business).
2. Your Instagram account must be a **Business or Creator** account linked to a Facebook Page.
3. In Graph API Explorer, generate a user token with these permissions:
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`,
   `instagram_basic`, `instagram_content_publish`, `business_management`.
4. Get a Page access token: `GET /me/accounts` returns each Page's `id` and `access_token`.
   Put these in `FB_PAGE_ID` and `FB_PAGE_ACCESS_TOKEN`.
5. Get your Instagram user id: `GET /{page-id}?fields=instagram_business_account`.
   Put it in `IG_USER_ID`, and use the same Page token as `IG_ACCESS_TOKEN`.
6. Exchange for a long-lived token so you don't have to refresh it hourly.

While the app is in Development mode it works for accounts you own, with no app review needed.

## Use

```
python multi_upload.py my_video.mp4 --title "My title" \
    --description "About this video" --tags travel,vlog \
    --platforms youtube,facebook,instagram --privacy private
```

- `--platforms` lets you pick a subset, e.g. `--platforms youtube,instagram`.
- `--privacy` applies to YouTube (default `private` so you can test safely).
- `--instagram-video-url https://...` makes Instagram fetch from a public URL instead of uploading directly.

## Format tips
- Use MP4 (H.264 video, AAC audio).
- Instagram Reels: vertical 9:16, 3 seconds to 15 minutes.
- YouTube Shorts: vertical, under 3 minutes (add `#Shorts` to the title or description).
- If one platform fails, the others still upload; the summary at the end shows each result.
