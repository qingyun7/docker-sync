"""
Core automation logic for publishing a Weibo post with video and/or images.

All complex browser interactions are hardcoded here so that a calling agent
(even a non-VL, low-intelligence model) only needs to supply:
    - text   : the post body
    - video  : optional path to a video file
    - images : optional list of image paths

Every DOM selector, retry strategy, timing, JS injection, and verification
step is managed internally. The caller gets back a simple result dict.
"""

import asyncio
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Optional

from playwright.async_api import async_playwright

from .cors_server import CORSFileServer
from . import js_snippets as JS
from .vision_verifier import verify_screenshot

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MIME_MAP: dict[str, str] = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".m4v": "video/mp4",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}

DEFAULT_PROFILE_DIR = os.path.expanduser("~/.weibo_browser_profile")
DEFAULT_CORS_PORT = 18888

# How long to wait for thumbnails to appear after file injection
_VIDEO_THUMBNAIL_WAIT_MS = 9_000
_IMAGE_THUMBNAIL_WAIT_MS = 3_000
_POST_SEND_WAIT_MS = 5_000


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def post_weibo(
    text: str,
    video: Optional[str] = None,
    images: Optional[list] = None,
    headless: bool = False,
    vision_verify: bool = True,
    profile_dir: str = DEFAULT_PROFILE_DIR,
    cors_port: int = DEFAULT_CORS_PORT,
) -> dict:
    """
    Publish a Weibo post with optional video and images.

    **Browser session**: Uses a persistent Chromium profile at `profile_dir`.
    On the very first run, launch with ``headless=False`` and log into
    weibo.com manually; the session cookie is saved to the profile and reused
    on all subsequent runs.

    **Vision verification**: When ``vision_verify=True`` and
    ``ANTHROPIC_API_KEY`` is set, Claude-haiku checks each key step
    (login state, text entry, thumbnails, send confirmation) via screenshot.
    If the API key is absent the checks are silently skipped.

    Args:
        text: Body text of the post (required).
        video: Absolute path to a video file (optional).
        images: List of absolute paths to image files (optional).
        headless: Run browser without a visible window.
        vision_verify: Enable Claude vision checkpoint verification.
        profile_dir: Persistent browser profile directory.
        cors_port: Port for the local CORS file server.

    Returns:
        On success::

            {"ok": True, "url": "https://weibo.com/...", "message": "..."}

        On failure::

            {"ok": False, "error": "...", "step": "<step_name>"}
    """
    images = images or []

    # ── Input validation ───────────────────────────────────────────────────
    if not text:
        return {"ok": False, "error": "text is required", "step": "validate"}

    all_files: list[tuple[str, Path]] = []

    if video:
        vp = Path(video)
        if not vp.exists():
            return {"ok": False, "error": f"video not found: {video}", "step": "validate"}
        all_files.append(("video", vp))

    for img in images:
        ip = Path(img)
        if not ip.exists():
            return {"ok": False, "error": f"image not found: {img}", "step": "validate"}
        all_files.append(("image", ip))

    # ── Stage files into a temp dir with ASCII-safe names ──────────────────
    tmpdir = tempfile.mkdtemp(prefix="weibo_post_")
    video_configs: list[dict] = []
    image_configs: list[dict] = []

    try:
        for idx, (ftype, src) in enumerate(all_files):
            ext = src.suffix.lower()
            safe_name = f"{ftype}_{idx:02d}{ext}"
            shutil.copy2(src, Path(tmpdir) / safe_name)
            mime = MIME_MAP.get(ext, "application/octet-stream")
            cfg = {
                "url": f"http://127.0.0.1:{cors_port}/{safe_name}",
                "name": safe_name,
                "mime": mime,
                "type": ftype,
            }
            (video_configs if ftype == "video" else image_configs).append(cfg)

        # ── Start CORS server ──────────────────────────────────────────────
        with CORSFileServer(directory=tmpdir, port=cors_port):
            time.sleep(0.6)  # give the server a moment to bind

            async with async_playwright() as pw:
                os.makedirs(profile_dir, exist_ok=True)
                context = await pw.chromium.launch_persistent_context(
                    user_data_dir=profile_dir,
                    headless=headless,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-first-run",
                        "--no-default-browser-check",
                    ],
                    viewport={"width": 1280, "height": 900},
                    locale="zh-CN",
                    timezone_id="Asia/Shanghai",
                )
                page = context.pages[0] if context.pages else await context.new_page()

                result = await _run_post_flow(
                    page=page,
                    text=text,
                    video_configs=video_configs,
                    image_configs=image_configs,
                    vision_verify=vision_verify,
                )

                await context.close()
                return result

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def post_weibo_sync(
    text: str,
    video: Optional[str] = None,
    images: Optional[list] = None,
    **kwargs,
) -> dict:
    """Synchronous wrapper around :func:`post_weibo` for non-async callers."""
    return asyncio.run(post_weibo(text=text, video=video, images=images, **kwargs))


# ---------------------------------------------------------------------------
# Internal: step-by-step posting flow
# ---------------------------------------------------------------------------

async def _run_post_flow(
    page,
    text: str,
    video_configs: list[dict],
    image_configs: list[dict],
    vision_verify: bool,
) -> dict:
    """Execute the full post flow on an already-open Playwright page."""

    # ── Step 1: Navigate to Weibo ──────────────────────────────────────────
    try:
        await page.goto("https://weibo.com", wait_until="networkidle", timeout=30_000)
    except Exception:
        # networkidle can time out on heavy pages; domcontentloaded is enough
        await page.goto("https://weibo.com", wait_until="domcontentloaded", timeout=30_000)
    await page.wait_for_timeout(2_500)

    if vision_verify:
        ss = await page.screenshot(type="png")
        v = verify_screenshot(
            ss,
            "Is weibo.com loaded and the user appears to be logged in? "
            "There should be a compose/text editor area visible. "
            "Answer false if you see only a login page.",
        )
        if not v["ok"]:
            return {
                "ok": False,
                "error": f"Weibo not logged in or page failed: {v['reason']}",
                "step": "login_check",
            }

    # ── Step 2: Enter post text ────────────────────────────────────────────
    textarea = page.locator("textarea").first
    try:
        await textarea.click(timeout=10_000)
    except Exception:
        return {"ok": False, "error": "Could not find or click the compose textarea", "step": "text_input"}

    await page.wait_for_timeout(300)
    await page.keyboard.press("Control+a")
    await page.keyboard.press("Delete")
    await textarea.type(text, delay=25)
    await page.wait_for_timeout(500)

    if vision_verify:
        ss = await page.screenshot(type="png")
        v = verify_screenshot(
            ss,
            f"Is the following text visible in the Weibo compose editor? "
            f"First 40 chars: '{text[:40]}'",
        )
        if not v["ok"]:
            return {
                "ok": False,
                "error": f"Text input verification failed: {v['reason']}",
                "step": "text_input",
            }

    # ── Step 3a: Inject video (separate from images for stability) ─────────
    if video_configs:
        inject_err = await _inject_files(page, video_configs, "video")
        if inject_err:
            return inject_err

        await page.wait_for_timeout(_VIDEO_THUMBNAIL_WAIT_MS)

        if vision_verify:
            ok = await _verify_thumbnails(page, has_video=True, has_image=False)
            if not ok:
                return {
                    "ok": False,
                    "error": "Video thumbnail did not appear after injection",
                    "step": "video_thumbnail",
                }

    # ── Step 3b: Inject images ─────────────────────────────────────────────
    if image_configs:
        inject_err = await _inject_files(page, image_configs, "image")
        if inject_err:
            return inject_err

        await page.wait_for_timeout(_IMAGE_THUMBNAIL_WAIT_MS)

        if vision_verify:
            ok = await _verify_thumbnails(page, has_video=False, has_image=True)
            if not ok:
                return {
                    "ok": False,
                    "error": "Image thumbnail did not appear after injection",
                    "step": "image_thumbnail",
                }

    # ── Step 4: Click send ─────────────────────────────────────────────────
    send_result = await page.evaluate(JS.CLICK_SEND_JS)
    if not send_result.get("ok"):
        return {
            "ok": False,
            "error": f"Could not click 发送 button: {send_result}",
            "step": "send",
        }

    await page.wait_for_timeout(_POST_SEND_WAIT_MS)

    # Verify editor cleared (lightweight DOM check first)
    editor_state = await page.evaluate(JS.CHECK_EDITOR_EMPTY_JS)
    if editor_state.get("found") and not editor_state.get("empty"):
        if vision_verify:
            ss = await page.screenshot(type="png")
            v = verify_screenshot(
                ss,
                "Has the Weibo post been sent? "
                "The compose editor should be empty or show placeholder text "
                "like '有什么新鲜事想分享给大家？'.",
            )
            if not v["ok"]:
                return {
                    "ok": False,
                    "error": f"Post may not have been sent: {v['reason']}",
                    "step": "send_verify",
                }

    # ── Step 5: Capture post URL ───────────────────────────────────────────
    await page.wait_for_timeout(2_000)
    url = await page.evaluate(JS.GET_LATEST_WEIBO_URL_JS)

    return {
        "ok": True,
        "url": url or "(URL pending — video transcoding may take 1–3 min)",
        "message": "Post published successfully",
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _inject_files(page, configs: list[dict], label: str) -> Optional[dict]:
    """Run JS file injection and return an error dict on failure, else None."""
    results = await page.evaluate(JS.INJECT_FILES_JS, configs)
    failed = [r for r in results if not r.get("ok")]
    if failed:
        return {
            "ok": False,
            "error": f"{label} fetch/inject failed: {[f['error'] for f in failed]}",
            "step": f"{label}_inject",
        }
    return None


async def _verify_thumbnails(page, has_video: bool, has_image: bool) -> bool:
    """
    Use Claude vision to confirm that the expected media thumbnails are visible.
    Returns True if verified (or if vision is unavailable), False on mismatch.
    Retries once with an extra 6-second wait before giving up.
    """
    what = []
    if has_video:
        what.append("a video thumbnail (possibly showing a duration like '0:31')")
    if has_image:
        what.append("one or more image thumbnails")
    question = (
        "In the Weibo compose editor at the bottom, can you see "
        + " and ".join(what)
        + "?"
    )

    ss = await page.screenshot(type="png")
    v = verify_screenshot(ss, question)
    if v["ok"]:
        return True

    # One retry after additional wait
    await page.wait_for_timeout(6_000)
    ss = await page.screenshot(type="png")
    v = verify_screenshot(ss, question)
    return v["ok"]
