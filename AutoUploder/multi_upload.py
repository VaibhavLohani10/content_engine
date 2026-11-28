#!/usr/bin/env python3
"""Upload one video to YouTube, Facebook (Page) and Instagram (Reels) at once.

Usage:
    python multi_upload.py video.mp4 --title "My title" --description "Hello" \
        --tags travel,vlog --platforms youtube,facebook,instagram
"""
import argparse
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from dotenv import load_dotenv

load_dotenv()

GRAPH_VERSION = os.getenv("GRAPH_API_VERSION", "v21.0")
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"
GRAPH_VIDEO = f"https://graph-video.facebook.com/{GRAPH_VERSION}"
RUPLOAD = f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}"


def _check(resp):
    try:
        data = resp.json()
    except ValueError:
        resp.raise_for_status()
        raise
    if resp.status_code >= 400 or "error" in data:
        raise RuntimeError(f"API error: {data}")
    return data


# --------------------------------------------------------------------------- YouTube
def upload_youtube(path, title, description, tags, privacy):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    scopes = ["https://www.googleapis.com/auth/youtube.upload"]
    secrets = os.getenv("YOUTUBE_CLIENT_SECRETS", "client_secret.json")
    token_file = os.getenv("YOUTUBE_TOKEN_FILE", "youtube_token.json")

    creds = None
    if os.path.exists(token_file):
        creds = Credentials.from_authorized_user_file(token_file, scopes)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(secrets, scopes)
            creds = flow.run_local_server(port=0)
        with open(token_file, "w") as f:
            f.write(creds.to_json())

    yt = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags,
            "categoryId": os.getenv("YOUTUBE_CATEGORY_ID", "22"),
        },
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(path, chunksize=8 * 1024 * 1024, resumable=True)
    request = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()
    return f"https://www.youtube.com/watch?v={response['id']}"


# --------------------------------------------------------------------------- Facebook
def upload_facebook(path, title, description):
    page_id = os.environ["FB_PAGE_ID"]
    token = os.environ["FB_PAGE_ACCESS_TOKEN"]
    with open(path, "rb") as f:
        resp = requests.post(
            f"{GRAPH_VIDEO}/{page_id}/videos",
            data={"access_token": token, "title": title, "description": description},
            files={"source": f},
            timeout=3600,
        )
    data = _check(resp)
    return f"https://www.facebook.com/{page_id}/videos/{data['id']}"


# --------------------------------------------------------------------------- Instagram
def upload_instagram(path, caption, video_url=None):
    ig_id = os.environ["IG_USER_ID"]
    token = os.environ["IG_ACCESS_TOKEN"]

    params = {"access_token": token, "media_type": "REELS", "caption": caption}
    if video_url:
        params["video_url"] = video_url
    else:
        params["upload_type"] = "resumable"
    container = _check(requests.post(f"{GRAPH}/{ig_id}/media", data=params, timeout=120))["id"]

    if not video_url:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            resp = requests.post(
                f"{RUPLOAD}/{container}",
                headers={
                    "Authorization": f"OAuth {token}",
                    "offset": "0",
                    "file_size": str(size),
                },
                data=f,
                timeout=3600,
            )
        _check(resp)

    # Wait for Instagram to finish processing the video.
    for _ in range(120):
        status = _check(
            requests.get(
                f"{GRAPH}/{container}",
                params={"fields": "status_code,status", "access_token": token},
                timeout=60,
            )
        )
        code = status.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {status}")
        time.sleep(5)
    else:
        raise RuntimeError("Instagram processing timed out")

    media = _check(
        requests.post(
            f"{GRAPH}/{ig_id}/media_publish",
            data={"creation_id": container, "access_token": token},
            timeout=120,
        )
    )
    info = _check(
        requests.get(
            f"{GRAPH}/{media['id']}",
            params={"fields": "permalink", "access_token": token},
            timeout=60,
        )
    )
    return info.get("permalink", f"media id {media['id']}")


# --------------------------------------------------------------------------- main
def main():
    p = argparse.ArgumentParser(description="Upload a video to YouTube, Facebook and Instagram.")
    p.add_argument("video", help="Path to the video file (MP4 recommended)")
    p.add_argument("--title", required=True)
    p.add_argument("--description", default="")
    p.add_argument("--tags", default="", help="Comma-separated tags (YouTube)")
    p.add_argument("--platforms", default="youtube,facebook,instagram")
    p.add_argument("--privacy", default="private", choices=["private", "unlisted", "public"],
                   help="YouTube privacy (default: private, for safe testing)")
    p.add_argument("--instagram-video-url", help="Public URL of the video; skips direct upload for Instagram")
    args = p.parse_args()

    if not os.path.isfile(args.video):
        sys.exit(f"File not found: {args.video}")

    platforms = [x.strip().lower() for x in args.platforms.split(",") if x.strip()]
    tags = [t.strip() for t in args.tags.split(",") if t.strip()]
    caption = args.description or args.title
    if tags:
        caption += "\n\n" + " ".join("#" + t.replace(" ", "") for t in tags)

    jobs = {}
    if "youtube" in platforms:
        jobs["youtube"] = lambda: upload_youtube(args.video, args.title, args.description, tags, args.privacy)
    if "facebook" in platforms:
        jobs["facebook"] = lambda: upload_facebook(args.video, args.title, args.description)
    if "instagram" in platforms:
        jobs["instagram"] = lambda: upload_instagram(args.video, caption, args.instagram_video_url)

    if not jobs:
        sys.exit("No valid platforms chosen. Use: youtube, facebook, instagram")

    # YouTube may open a browser for first-time login, so run it alone first.
    results = {}
    if "youtube" in jobs:
        try:
            results["youtube"] = ("ok", jobs.pop("youtube")())
        except Exception as e:  # noqa: BLE001
            results["youtube"] = ("failed", str(e))

    with ThreadPoolExecutor() as pool:
        futures = {name: pool.submit(fn) for name, fn in jobs.items()}
        for name, fut in futures.items():
            try:
                results[name] = ("ok", fut.result())
            except Exception as e:  # noqa: BLE001
                results[name] = ("failed", str(e))

    print("\n=== Results ===")
    failed = False
    for name, (state, info) in results.items():
        print(f"{name:10} {state:7} {info}")
        failed |= state != "ok"
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
