from __future__ import annotations

import csv
import json
import queue
import re
import subprocess
import threading
import traceback
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext

try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
except ImportError:  # pragma: no cover - user-facing fallback
    Image = None
    ImageDraw = None
    ImageFont = None
    ImageOps = None

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - user-facing fallback
    sync_playwright = None


APP_TITLE = "Facebook Comment Capture"
DEFAULT_OUTPUT_DIR = Path.cwd() / "output"
DEFAULT_VIEWPORT = {"width": 1440, "height": 1080}
DEFAULT_SCROLL_PAUSE_MS = 1500
BOTTOM_PATIENCE_ROUNDS = 3
MIN_SCROLL_ROUNDS = 3
BROWSER_CHANNEL = "msedge"
IMAGE_DUPLICATE_DISTANCE = 0

ARTICLE_SELECTORS = [
    "div[role='article']",
    "[data-ad-preview='message']",
    "div[aria-label*='Comment']",
]

FONT_CANDIDATES = [
    Path(r"C:\Windows\Fonts\LeelawUI.ttf"),
    Path(r"C:\Windows\Fonts\LeelUIsl.ttf"),
    Path(r"C:\Windows\Fonts\SegoeUI.ttf"),
    Path(r"C:\Windows\Fonts\arial.ttf"),
    Path(r"C:\Windows\Fonts\tahoma.ttf"),
]

IMAGE_ENHANCE_MIN_WIDTH = 1600


@dataclass
class CommentRecord:
    index: int
    text: str
    source_selector: str
    dom_index: int
    extracted_at: str
    image_path: str = ""
    image_mode: str = ""
    note: str = ""


def timestamp_slug() -> str:
    return datetime.now().strftime("%Y-%m-%d_%H%M%S")


def safe_short_code(url: str) -> str:
    patterns = [
        r"/share/p/([A-Za-z0-9_-]+)/?",
        r"/posts?/([A-Za-z0-9_-]+)/?",
        r"/groups/([A-Za-z0-9_.-]+)/permalink/(\d+)/?",
        r"/groups/([A-Za-z0-9_.-]+)/?",
        r"facebook\.com/([A-Za-z0-9_-]+)/?",
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            if match.lastindex and match.lastindex >= 2 and match.group(2):
                return match.group(2)
            return match.group(1)
    return "facebook"


def normalize_text(text: str) -> str:
    lines = [line.strip() for line in text.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def enhance_image_for_reading(source_path: Path, target_path: Optional[Path] = None) -> None:
    if Image is None or ImageOps is None:
        raise RuntimeError("Pillow is required for image enhancement.")

    target_path = target_path or source_path
    with Image.open(source_path) as img:
        image = ImageOps.exif_transpose(img).convert("RGB")
        resample = getattr(Image, "Resampling", Image).LANCZOS

        if image.width < IMAGE_ENHANCE_MIN_WIDTH:
            ratio = IMAGE_ENHANCE_MIN_WIDTH / max(image.width, 1)
            new_size = (IMAGE_ENHANCE_MIN_WIDTH, max(1, int(image.height * ratio)))
            image = image.resize(new_size, resample)

        image = ImageOps.autocontrast(image)

        image.save(target_path)


def find_edge_executable() -> Optional[Path]:
    candidates = [
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path.home() / r"AppData\Local\Microsoft\Edge\Application\msedge.exe",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def launch_edge_persistent_context(p, profile_dir: Path, logger):
    launch_kwargs = {
        "user_data_dir": str(profile_dir),
        "headless": False,
        "viewport": None,
        "locale": "en-US",
        "slow_mo": 25,
        "ignore_default_args": ["--no-sandbox"],
        "args": [
            "--start-maximized",
            "--window-size=1920,1080",
        ],
    }

    edge_exe = find_edge_executable()
    if edge_exe is not None:
        launch_kwargs["executable_path"] = str(edge_exe)
        logger(f"Using Edge executable: {edge_exe}")
    else:
        launch_kwargs["channel"] = BROWSER_CHANNEL
        logger("Edge executable was not found; falling back to Playwright msedge channel.")

    return p.chromium.launch_persistent_context(**launch_kwargs)


def launch_manual_edge_browser(url: str, profile_dir: Path, logger) -> subprocess.Popen[object]:
    edge_exe = find_edge_executable()
    if edge_exe is None:
        raise RuntimeError("Microsoft Edge was not found on this machine.")

    profile_dir = ensure_dir(profile_dir)
    args = [
        str(edge_exe),
        "--new-window",
        "--start-maximized",
        "--window-size=1920,1080",
        "--no-first-run",
        "--no-default-browser-check",
        f"--user-data-dir={profile_dir}",
        url,
    ]
    logger(f"Launching Edge manually: {edge_exe}")
    logger(f"Opening URL: {url}")
    return subprocess.Popen(args)


def build_run_dir(output_root: Path, url: str) -> Path:
    code = safe_short_code(url)
    run_name = f"{timestamp_slug()}_{code}"
    return ensure_dir(output_root / run_name)


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def write_csv(path: Path, rows: Iterable[CommentRecord]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "index",
        "text",
        "source_selector",
        "dom_index",
        "extracted_at",
        "image_path",
        "image_mode",
        "note",
    ]
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))


def find_font(size: int) -> Optional[object]:
    if ImageFont is None:
        return None
    for font_path in FONT_CANDIDATES:
        if font_path.exists():
            return ImageFont.truetype(str(font_path), size=size)
    return ImageFont.load_default()


def wrap_text(text: str, draw, font, max_width: int) -> list[str]:
    wrapped_lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        if not paragraph.strip():
            wrapped_lines.append("")
            continue
        words = paragraph.split(" ")
        current = ""
        for word in words:
            candidate = word if not current else f"{current} {word}"
            bbox = draw.textbbox((0, 0), candidate, font=font)
            width = bbox[2] - bbox[0]
            if width <= max_width:
                current = candidate
            else:
                if current:
                    wrapped_lines.append(current)
                current = word
        if current:
            wrapped_lines.append(current)
    return wrapped_lines


def measure_text_block(draw, font, lines: list[str], line_gap: int) -> tuple[int, int]:
    if not lines:
        return 0, 0
    widths = []
    heights = []
    for line in lines:
        bbox = draw.textbbox((0, 0), line or " ", font=font)
        widths.append(bbox[2] - bbox[0])
        heights.append(bbox[3] - bbox[1])
    total_height = sum(heights) + max(0, len(lines) - 1) * line_gap
    return max(widths), total_height


def render_comment_card(record: CommentRecord, out_path: Path, width: int = 1400) -> None:
    if Image is None or ImageDraw is None:
        raise RuntimeError("Pillow is not installed. Run: pip install -r requirements.txt")

    margin = 48
    padding = 28
    header_font = find_font(30)
    body_font = find_font(28)
    meta_font = find_font(20)

    if header_font is None or body_font is None or meta_font is None:
        raise RuntimeError("Could not load a usable font for rendering.")

    probe = Image.new("RGB", (width, 200), "white")
    draw = ImageDraw.Draw(probe)

    header_lines = [f"Comment #{record.index}", record.source_selector]
    body_lines = wrap_text(normalize_text(record.text), draw, body_font, width - 2 * (margin + padding))
    if not body_lines:
        body_lines = ["[empty comment text]"]
    meta_lines = [record.extracted_at, record.note or "capture"]

    header_w, header_h = measure_text_block(draw, header_font, header_lines, 8)
    body_w, body_h = measure_text_block(draw, body_font, body_lines, 10)
    meta_w, meta_h = measure_text_block(draw, meta_font, meta_lines, 6)

    inner_width = max(header_w, body_w, meta_w)
    image_height = margin * 2 + padding * 2 + header_h + body_h + meta_h + 36
    image_height = max(image_height, 240)

    bg = Image.new("RGB", (width, image_height), "#f7f7f5")
    draw = ImageDraw.Draw(bg)

    card_left = margin
    card_top = margin
    card_right = width - margin
    card_bottom = image_height - margin
    draw.rounded_rectangle(
        (card_left, card_top, card_right, card_bottom),
        radius=26,
        fill="white",
        outline="#dcdcdc",
        width=2,
    )

    x = card_left + padding
    y = card_top + padding
    accent = "#1b74e4"
    draw.rounded_rectangle((x, y, x + 20, y + 120), radius=10, fill=accent)
    x += 42

    for line in header_lines:
        draw.text((x, y), line, fill="#111111", font=header_font)
        bbox = draw.textbbox((x, y), line, font=header_font)
        y = bbox[3] + 10

    y += 8
    draw.line((card_left + padding, y, card_right - padding, y), fill="#e5e5e5", width=2)
    y += 24

    body_x = card_left + padding
    for line in body_lines:
        draw.text((body_x, y), line, fill="#222222", font=body_font)
        bbox = draw.textbbox((body_x, y), line or " ", font=body_font)
        y = bbox[3] + 10

    y += 18
    draw.line((card_left + padding, y, card_right - padding, y), fill="#efefef", width=1)
    y += 16

    meta_color = "#6b7280"
    for line in meta_lines:
        draw.text((card_left + padding, y), line, fill=meta_color, font=meta_font)
        bbox = draw.textbbox((card_left + padding, y), line, font=meta_font)
        y = bbox[3] + 6

    bg.save(out_path)


def looks_like_comment(text: str) -> bool:
    cleaned = normalize_text(text)
    if not cleaned:
        return False
    if len(cleaned) < 8:
        return False
    if cleaned.lower() in {"like", "reply", "share"}:
        return False
    words = cleaned.split()
    if len(words) == 1 and len(cleaned) < 16:
        return False
    return True


def candidate_signature(text: str) -> str:
    return re.sub(r"\s+", " ", normalize_text(text).lower()).strip()


def image_ahash(path: Path, size: int = 8) -> int:
    if Image is None:
        raise RuntimeError("Pillow is required for image deduplication.")

    with Image.open(path) as img:
        resample = getattr(Image, "Resampling", Image).LANCZOS
        gray = img.convert("L").resize((size, size), resample)
        pixels = list(gray.getdata())
        avg = sum(pixels) / len(pixels)
        bits = 0
        for idx, value in enumerate(pixels):
            if value >= avg:
                bits |= 1 << idx
        return bits


def image_hamming_distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def is_duplicate_image(path: Path, seen_hashes: list[int], threshold: int = IMAGE_DUPLICATE_DISTANCE) -> bool:
    current_hash = image_ahash(path)
    for existing_hash in seen_hashes:
        if image_hamming_distance(current_hash, existing_hash) <= threshold:
            return True
    seen_hashes.append(current_hash)
    return False


def is_tall_image(path: Path) -> bool:
    if Image is None:
        raise RuntimeError("Pillow is required for image dimension checks.")

    with Image.open(path) as img:
        return img.height > img.width


def is_too_short_image(path: Path, min_height: int = 50) -> bool:
    if Image is None:
        raise RuntimeError("Pillow is required for image dimension checks.")

    with Image.open(path) as img:
        return img.height < min_height


def collect_comment_candidates(
    page,
    seen_keys: Optional[set[str]] = None,
) -> list[dict]:
    seen: set[str] = set()
    candidates: list[dict] = []

    for selector in ARTICLE_SELECTORS:
        loc = page.locator(selector)
        try:
            count = loc.count()
        except Exception:
            continue

        start_index = 1 if selector == "div[role='article']" and count > 1 else 0
        for dom_index in range(start_index, count):
            element = loc.nth(dom_index)
            try:
                text = normalize_text(element.inner_text(timeout=3000))
            except Exception:
                continue

            if not looks_like_comment(text):
                continue

            key = candidate_signature(text)
            if key in seen or (seen_keys is not None and key in seen_keys):
                continue

            seen.add(key)
            candidates.append(
                {
                    "selector": selector,
                    "dom_index": dom_index,
                    "text": text,
                }
            )

    return candidates


def best_effort_scroll(page) -> dict:
    return page.evaluate(
        """() => {
            const amount = Math.max(window.innerHeight * 0.9, 1200);
            const scrollables = Array.from(document.querySelectorAll('*')).filter((el) => {
                if (!el || !el.isConnected) return false;
                const style = window.getComputedStyle(el);
                if (!style) return false;
                if (!/(auto|scroll)/i.test(style.overflowY)) return false;
                if (el.scrollHeight <= el.clientHeight + 50) return false;
                const rect = el.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
            });

            scrollables.sort((a, b) => {
                const aScore = a.scrollHeight - a.clientHeight;
                const bScore = b.scrollHeight - b.clientHeight;
                return bScore - aScore;
            });

            const target = scrollables[0];
            if (target) {
                const before = target.scrollTop;
                const maxTop = Math.max(target.scrollHeight - target.clientHeight, 0);
                target.scrollTop = Math.min(before + amount, maxTop);
                return {
                    mode: 'element',
                    moved: target.scrollTop !== before,
                    top: target.scrollTop,
                    maxTop,
                    scrollHeight: target.scrollHeight,
                    clientHeight: target.clientHeight,
                };
            }

            const scrollingElement = document.scrollingElement || document.documentElement;
            const before = scrollingElement.scrollTop;
            const maxTop = Math.max(scrollingElement.scrollHeight - scrollingElement.clientHeight, 0);
            scrollingElement.scrollTop = Math.min(before + amount, maxTop);
            return {
                mode: 'window',
                moved: scrollingElement.scrollTop !== before,
                top: scrollingElement.scrollTop,
                maxTop,
                scrollHeight: scrollingElement.scrollHeight,
                clientHeight: scrollingElement.clientHeight,
            };
        }"""
    )


def auto_scroll_and_collect(page, pause_ms: int, logger) -> list[dict]:
    collected: list[dict] = []
    seen_keys: set[str] = set()
    previous_count = -1
    stable_rounds = 0
    no_new_rounds = 0

    step = 0
    while True:
        step += 1
        page.mouse.wheel(0, 3200)
        try:
            scroll_info = best_effort_scroll(page)
        except Exception as exc:
            scroll_info = {"mode": "error", "error": str(exc)}
        page.wait_for_timeout(pause_ms)

        before_count = len(collected)
        new_candidates = collect_comment_candidates(page, seen_keys=seen_keys)
        for candidate in new_candidates:
            key = candidate_signature(candidate["text"])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            collected.append(candidate)

        try:
            current_count = page.locator("div[role='article']").count()
        except Exception:
            current_count = previous_count

        logger(
            f"scroll {step}: article_count={current_count}, "
            f"new_comments={len(collected) - before_count}, scroll_mode={scroll_info.get('mode')}"
        )
        if current_count == previous_count:
            stable_rounds += 1
        else:
            stable_rounds = 0
        if len(collected) == before_count:
            no_new_rounds += 1
        else:
            no_new_rounds = 0
        previous_count = current_count

        if step >= MIN_SCROLL_ROUNDS and stable_rounds >= BOTTOM_PATIENCE_ROUNDS and no_new_rounds >= BOTTOM_PATIENCE_ROUNDS:
            break

    final_candidates = collect_comment_candidates(page, seen_keys=seen_keys)
    for candidate in final_candidates:
        key = candidate_signature(candidate["text"])
        if key in seen_keys:
            continue
        seen_keys.add(key)
        collected.append(candidate)

    return collected


def capture_post(
    post_url: str,
    output_root: Path,
    logger,
    stop_event: threading.Event,
    scroll_pause_ms: int = DEFAULT_SCROLL_PAUSE_MS,
) -> Path:
    if sync_playwright is None:
        raise RuntimeError(
            "Playwright is not installed. Install dependencies first."
        )

    run_dir = build_run_dir(output_root, post_url)
    ensure_dir(run_dir)

    input_dir = ensure_dir(run_dir / "input")
    raw_dir = ensure_dir(run_dir / "raw")
    raw_screenshots_dir = ensure_dir(raw_dir / "screenshots")
    images_dir = ensure_dir(run_dir / "images" / "comments")
    metadata_dir = ensure_dir(run_dir / "metadata")
    logs_dir = ensure_dir(run_dir / "logs")
    temp_dir = ensure_dir(run_dir / "temp")

    profile_dir = ensure_dir(output_root / ".browser_profile")

    write_text(input_dir / "source_url.txt", post_url)

    run_meta = {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "source_url": post_url,
        "output_root": str(output_root),
        "run_dir": str(run_dir),
        "status": "running",
    }
    write_json(metadata_dir / "run.json", run_meta)

    collected: list[CommentRecord] = []
    page_source_path = raw_dir / "page_source.html"
    page_screenshot_initial_path = raw_screenshots_dir / "post_page_initial.png"
    page_screenshot_scrolled_path = raw_screenshots_dir / "post_page_scrolled.png"
    comments_json_path = metadata_dir / "comments.json"
    comments_csv_path = metadata_dir / "comments.csv"
    post_meta_path = metadata_dir / "post.json"
    seen_image_hashes: list[int] = []

    with sync_playwright() as p:
        logger("Launching Microsoft Edge with a persistent profile...")
        context = launch_edge_persistent_context(p, profile_dir, logger)
        context.set_default_timeout(15000)
        page = context.pages[0] if context.pages else context.new_page()

        try:
            logger("Opening post URL...")
            page.goto(post_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(6000)

            if stop_event.is_set():
                logger("Stopped before capture started.")
                return run_dir

            logger("Saving initial page artifacts...")
            write_text(page_source_path, page.content())
            page.screenshot(path=str(page_screenshot_initial_path), full_page=True)
            write_json(
                post_meta_path,
                {
                    "source_url": post_url,
                    "resolved_url": page.url,
                    "title": page.title(),
                    "captured_at": datetime.now().isoformat(timespec="seconds"),
                },
            )

            logger("Scrolling to load comments and harvesting candidates...")
            raw_candidates = auto_scroll_and_collect(page, scroll_pause_ms, logger)
            logger(f"Collected {len(raw_candidates)} unique candidate blocks.")

            if stop_event.is_set():
                logger("Stopped after scrolling.")
                return run_dir

            logger("Saving scrolled page screenshot...")
            page.screenshot(path=str(page_screenshot_scrolled_path), full_page=True)

            if not raw_candidates:
                logger("No candidate comment blocks were found. Saving only page artifacts.")

            for idx, candidate in enumerate(raw_candidates, start=1):
                if stop_event.is_set():
                    logger("Stop requested. Halting export loop.")
                    break

                selector = candidate["selector"]
                dom_index = candidate["dom_index"]
                text = candidate["text"]
                locator = page.locator(selector).nth(dom_index)
                temp_image_path = temp_dir / f"candidate_{idx:04d}.png"

                record = CommentRecord(
                    index=0,
                    text=text,
                    source_selector=selector,
                    dom_index=dom_index,
                    extracted_at=datetime.now().isoformat(timespec="seconds"),
                    note="element_screenshot",
                )

                image_path = images_dir / f"comment_{len(collected) + 1:04d}.png"
                saved = False
                try:
                    locator.scroll_into_view_if_needed(timeout=10000)
                    locator.screenshot(path=str(temp_image_path))
                    enhance_image_for_reading(temp_image_path)
                    saved = True
                    record.image_mode = "element_screenshot"
                except Exception as exc:
                    logger(f"Screenshot failed for comment {idx}: {exc}")
                    record.note = "rendered_fallback"
                    try:
                        render_comment_card(record, temp_image_path)
                        saved = True
                        record.image_mode = "rendered_card"
                    except Exception as render_exc:
                        record.note = f"failed: {render_exc}"
                        logger(f"Render fallback failed for comment {idx}: {render_exc}")

                if saved:
                    if is_tall_image(temp_image_path):
                        logger(f"Skipping tall image for candidate {idx}.")
                        try:
                            temp_image_path.unlink(missing_ok=True)
                        except Exception:
                            pass
                        continue

                    if is_too_short_image(temp_image_path):
                        logger(f"Skipping short image (<50px height) for candidate {idx}.")
                        try:
                            temp_image_path.unlink(missing_ok=True)
                        except Exception:
                            pass
                        continue

                    if is_duplicate_image(temp_image_path, seen_image_hashes):
                        logger(f"Skipping duplicate image for candidate {idx}.")
                        try:
                            temp_image_path.unlink(missing_ok=True)
                        except Exception:
                            pass
                        continue

                    record.index = len(collected) + 1
                    try:
                        temp_image_path.replace(image_path)
                    except Exception:
                        image_path = temp_image_path
                    record.image_path = str(image_path)
                    collected.append(record)

            write_json(comments_json_path, [asdict(row) for row in collected])
            write_csv(comments_csv_path, collected)

            write_json(
                metadata_dir / "run.json",
                {
                    "started_at": run_meta["started_at"],
                    "finished_at": datetime.now().isoformat(timespec="seconds"),
                    "source_url": post_url,
                    "resolved_url": page.url,
                    "run_dir": str(run_dir),
                    "image_count": len(collected),
                    "status": "completed" if not stop_event.is_set() else "stopped",
                },
            )

            logs_path = logs_dir / "run.log"
            write_text(
                logs_path,
                "\n".join(
                    [
                        f"source_url={post_url}",
                        f"resolved_url={page.url}",
                        f"image_count={len(collected)}",
                        f"status={'stopped' if stop_event.is_set() else 'completed'}",
                    ]
                ),
            )

            logger(f"Export complete: {len(collected)} images saved.")
            return run_dir
        finally:
            context.close()


class CaptureApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("900x640")
        self.minsize(860, 580)

        self.queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self.worker_thread: Optional[threading.Thread] = None
        self.manual_browser_process: Optional[subprocess.Popen[object]] = None
        self.stop_event = threading.Event()
        self.running = False
        self.capture_ready = False

        self.url_var = tk.StringVar(
            value="https://www.facebook.com/share/p/18U5KiHPVU"
        )
        self.output_var = tk.StringVar(value=str(DEFAULT_OUTPUT_DIR))
        self.status_var = tk.StringVar(value="Ready")
        self.scroll_pause_var = tk.IntVar(value=DEFAULT_SCROLL_PAUSE_MS)

        self._build_ui()
        self.after(150, self._poll_queue)

    def _build_ui(self) -> None:
        root = tk.Frame(self, padx=16, pady=16)
        root.pack(fill="both", expand=True)

        title = tk.Label(
            root,
            text="Facebook Comment Capture",
            font=("Segoe UI", 18, "bold"),
        )
        title.pack(anchor="w")

        subtitle = tk.Label(
            root,
            text="Capture accessible comments from a Facebook post and save them as images.",
            fg="#555555",
        )
        subtitle.pack(anchor="w", pady=(2, 14))

        form = tk.Frame(root)
        form.pack(fill="x")

        self._field(form, "Post URL", self.url_var, row=0)
        self._field(form, "Output folder", self.output_var, row=1, browse=True)
        self._field(form, "Scroll pause (ms)", self.scroll_pause_var, row=2, is_int=True)

        buttons = tk.Frame(root)
        buttons.pack(fill="x", pady=(14, 10))

        self.login_button = tk.Button(buttons, text="Open Browser", width=18, command=self.open_browser)
        self.login_button.pack(side="left")

        self.start_button = tk.Button(buttons, text="Prepare Capture", width=18, command=self.start_capture)
        self.start_button.pack(side="left")

        self.continue_button = tk.Button(
            buttons,
            text="Continue Capture",
            width=18,
            command=self.continue_capture,
            state="disabled",
        )
        self.continue_button.pack(side="left", padx=(10, 0))

        self.stop_button = tk.Button(buttons, text="Stop", width=14, command=self.stop_capture, state="disabled")
        self.stop_button.pack(side="left", padx=(10, 0))

        self.open_output_button = tk.Button(
            buttons, text="Open Output Folder", width=18, command=self.open_output_folder
        )
        self.open_output_button.pack(side="left", padx=(10, 0))

        status_row = tk.Frame(root)
        status_row.pack(fill="x", pady=(4, 8))

        tk.Label(status_row, text="Status:").pack(side="left")
        tk.Label(status_row, textvariable=self.status_var, fg="#0b5394").pack(side="left", padx=(6, 0))

        self.log_box = scrolledtext.ScrolledText(root, height=22, wrap="word")
        self.log_box.pack(fill="both", expand=True)
        self.log_box.insert("end", "Ready.\n")
        self.log_box.configure(state="disabled")

    def _field(
        self,
        parent,
        label: str,
        variable,
        row: int,
        browse: bool = False,
        is_int: bool = False,
    ) -> None:
        container = tk.Frame(parent)
        container.grid(row=row, column=0, sticky="ew", pady=4)
        parent.grid_columnconfigure(1, weight=1)

        tk.Label(container, text=label, width=16, anchor="w").pack(side="left")

        if is_int:
            entry = tk.Spinbox(container, from_=1, to=9999, textvariable=variable, width=16)
            entry.pack(side="left", fill="x", expand=False)
        else:
            entry = tk.Entry(container, textvariable=variable)
            entry.pack(side="left", fill="x", expand=True)

        if browse:
            tk.Button(container, text="Browse", command=self.browse_output_folder).pack(side="left", padx=(8, 0))

    def open_browser(self) -> None:
        if self.running:
            return

        output_root = Path(self.output_var.get()).expanduser()
        output_root.mkdir(parents=True, exist_ok=True)
        profile_dir = ensure_dir(output_root / ".browser_profile")
        url = self.url_var.get().strip() or "https://www.facebook.com/"

        if not url.lower().startswith("http"):
            messagebox.showwarning(APP_TITLE, "Please enter a valid post URL before opening the browser.")
            return

        existing = self.manual_browser_process
        if existing is not None:
            if existing.poll() is None:
                messagebox.showinfo(APP_TITLE, "The browser is already open. Please use that window first.")
                return
            self.manual_browser_process = None

        try:
            self.manual_browser_process = launch_manual_edge_browser(
                url=url,
                profile_dir=profile_dir,
                logger=lambda msg: self.queue.put(("log", msg)),
            )
            self.append_log("Manual browser opened.")
            self.append_log(
                "Use Edge to sign in or unhide comments, then close the browser window before clicking Continue Capture."
            )
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"Could not open Edge: {exc}")
            self.append_log(f"Failed to open Edge: {exc}")

    def browse_output_folder(self) -> None:
        selected = filedialog.askdirectory(title="Select output folder")
        if selected:
            self.output_var.set(selected)

    def open_output_folder(self) -> None:
        folder = Path(self.output_var.get()).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            import os
            import subprocess

            os.startfile(str(folder))  # type: ignore[attr-defined]
        except Exception:
            try:
                subprocess.Popen(["explorer", str(folder)])
            except Exception as exc:
                messagebox.showerror(APP_TITLE, f"Could not open folder: {exc}")

    def append_log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        line = f"[{timestamp}] {message}\n"
        self.log_box.configure(state="normal")
        self.log_box.insert("end", line)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        self.status_var.set(message)

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "log":
                    self.append_log(payload)
                elif kind == "done":
                    self.running = False
                    self.capture_ready = False
                    self.start_button.configure(state="normal")
                    self.continue_button.configure(state="disabled")
                    self.stop_button.configure(state="disabled")
                    self.login_button.configure(state="normal")
                    self.append_log(payload)
                elif kind == "error":
                    self.running = False
                    self.capture_ready = False
                    self.start_button.configure(state="normal")
                    self.continue_button.configure(state="disabled")
                    self.stop_button.configure(state="disabled")
                    self.login_button.configure(state="normal")
                    self.append_log(payload)
                    messagebox.showerror(APP_TITLE, payload)
        except queue.Empty:
            pass
        self.after(150, self._poll_queue)

    def start_capture(self) -> None:
        if self.running:
            return

        url = self.url_var.get().strip()
        output_root = Path(self.output_var.get()).expanduser()

        if not url:
            messagebox.showwarning(APP_TITLE, "Please enter a Facebook post URL.")
            return
        if "facebook.com" not in url.lower():
            messagebox.showwarning(APP_TITLE, "Please enter a Facebook URL.")
            return

        if not (output_root / ".browser_profile").exists():
            output_root.mkdir(parents=True, exist_ok=True)

        existing = self.manual_browser_process
        if existing is None or existing.poll() is not None:
            self.open_browser()
        else:
            self.append_log(
                "Manual browser is already open. Unhide the comments there, then close it and click Continue Capture."
            )

        existing = self.manual_browser_process
        if existing is None or existing.poll() is not None:
            messagebox.showwarning(
                APP_TITLE,
                "Could not prepare the manual browser. Please open it first, then unhide the comments and try again.",
            )
            return

        self.capture_ready = True
        self.start_button.configure(state="disabled")
        self.continue_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self.login_button.configure(state="normal")
        self.status_var.set("Waiting for manual unhide...")
        self.append_log("Step 1: unhide the comments manually in Edge.")
        self.append_log("Step 2: close the browser window and click Continue Capture.")

    def continue_capture(self) -> None:
        if self.running:
            return

        if not self.capture_ready:
            messagebox.showwarning(
                APP_TITLE,
                "Please click Prepare Capture first, then unhide the comments and close the browser window.",
            )
            return

        existing = self.manual_browser_process
        if existing is not None:
            if existing.poll() is None:
                messagebox.showwarning(
                    APP_TITLE,
                    "Please close the manual Edge browser window before starting capture.",
                )
                return
            self.manual_browser_process = None

        self._begin_capture()

    def _begin_capture(self) -> None:
        url = self.url_var.get().strip()
        output_root = Path(self.output_var.get()).expanduser()

        self.stop_event.clear()
        self.running = True
        self.capture_ready = False
        self.start_button.configure(state="disabled")
        self.continue_button.configure(state="disabled")
        self.login_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.status_var.set("Starting...")
        self.append_log(f"Starting capture for: {url}")
        self.append_log(f"Output folder: {output_root}")
        self.append_log("Using the manual browser session that was prepared in Step 1.")

        scroll_pause_ms = int(self.scroll_pause_var.get())

        def runner() -> None:
            try:
                run_dir = capture_post(
                    post_url=url,
                    output_root=output_root,
                    logger=lambda msg: self.queue.put(("log", msg)),
                    stop_event=self.stop_event,
                    scroll_pause_ms=scroll_pause_ms,
                )
                self.queue.put(("done", f"Finished. Results saved to: {run_dir}"))
            except Exception as exc:
                details = "".join(traceback.format_exception(exc))
                self.queue.put(("error", f"Capture failed: {exc}"))
                self.queue.put(("log", details))

        self.worker_thread = threading.Thread(target=runner, daemon=True)
        self.worker_thread.start()

    def stop_capture(self) -> None:
        if not self.running:
            return
        self.stop_event.set()
        self.append_log("Stop requested. The worker will exit after the current step.")


def main() -> None:
    app = CaptureApp()
    app.mainloop()


if __name__ == "__main__":
    main()
