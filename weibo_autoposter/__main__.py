"""
CLI entry point — enables `python -m weibo_autoposter`.

Designed for low-intelligence agent callers: one command, flat arguments,
JSON result on stdout, exit code 0/1.

Usage examples
--------------
# Text-only post
python -m weibo_autoposter --text "Hello Weibo!"

# Post with video
python -m weibo_autoposter --text "My video" --video /tmp/clip.mp4

# Post with video + image
python -m weibo_autoposter --text "Hello" --video /tmp/v.mp4 --image /tmp/img.png

# Multiple images
python -m weibo_autoposter --text "Photos" --image /tmp/1.jpg --image /tmp/2.jpg

# Disable vision verification (no ANTHROPIC_API_KEY needed)
python -m weibo_autoposter --text "Hello" --no-vision

# Headless (no visible browser window)
python -m weibo_autoposter --text "Hello" --headless

Output (always JSON)
--------------------
Success:  {"ok": true,  "url": "https://weibo.com/...", "message": "..."}
Failure:  {"ok": false, "error": "...", "step": "<step_name>"}

Exit codes
----------
0 → post published successfully
1 → any error occurred
"""

import argparse
import asyncio
import json
import sys

from .poster import post_weibo


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m weibo_autoposter",
        description="Publish a Weibo post with optional video and images.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--text", required=True, help="Post body text (required)")
    p.add_argument("--video", metavar="PATH", help="Path to video file (.mp4 etc.)")
    p.add_argument(
        "--image",
        action="append",
        dest="images",
        metavar="PATH",
        help="Path to an image file (repeat for multiple images)",
    )
    p.add_argument(
        "--no-vision",
        action="store_true",
        help="Disable Claude vision verification (faster; no ANTHROPIC_API_KEY needed)",
    )
    p.add_argument(
        "--headless",
        action="store_true",
        help="Run browser in headless mode (no visible window)",
    )
    p.add_argument(
        "--profile-dir",
        metavar="DIR",
        default=None,
        help="Persistent browser profile directory (default: ~/.weibo_browser_profile)",
    )
    p.add_argument(
        "--cors-port",
        type=int,
        default=18888,
        metavar="PORT",
        help="Local CORS file server port (default: 18888)",
    )
    return p


def main() -> None:
    args = _build_parser().parse_args()

    kwargs: dict = {
        "vision_verify": not args.no_vision,
        "headless": args.headless,
        "cors_port": args.cors_port,
    }
    if args.profile_dir:
        kwargs["profile_dir"] = args.profile_dir

    result = asyncio.run(
        post_weibo(
            text=args.text,
            video=args.video,
            images=args.images or [],
            **kwargs,
        )
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result.get("ok") else 1)


if __name__ == "__main__":
    main()
