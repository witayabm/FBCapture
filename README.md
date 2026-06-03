# Facebook Comment Capture

Python app for opening a Facebook post you can access, collecting visible comments from the page, and saving them as images with metadata.

## Current Flow

This version uses a manual browser flow:

1. Enter the `Post URL`
2. Click `Open Browser`
3. Use Edge manually to sign in or navigate as needed
4. Close the browser window
5. Click `Continue Capture`

The app uses a persistent Edge profile under the chosen output folder, so the session can be reused after the browser is closed.

## Install

This app only needs the dependencies listed in `requirements.txt`.

Create and activate the virtual environment first:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
```

Then install dependencies from inside the activated environment:

```bash
pip install -r requirements.txt
```

Make sure Microsoft Edge is installed on the machine. The app launches Edge through Playwright using the `msedge` channel or the installed Edge executable.

## Run

```bash
python facebook_comment_capture.py
```

## Inputs

- `Post URL`
- `Output folder`
- `Scroll pause (ms)`

## Scrolling Behavior

The app keeps scrolling until it stops finding new comment candidates, then it exits automatically.

If the page keeps loading new comments for a very long time, you can press `Stop` manually.

## Output Structure

```text
output/
  2026-06-01_142530_1EndVzCsgu/
    input/
    raw/
    images/
    metadata/
    logs/
    temp/
```

## Notes

- The app does not auto-submit Facebook login anymore.
- If Facebook shows checkpoint, CAPTCHA, or 2FA, handle it manually in the browser window.
- If no comments are found, the app still saves page artifacts and logs the run.
- Captured comment screenshots are lightly enhanced before saving to make text easier to read later.
- If you need better comment detection for your exact Facebook layout, we can tune the selectors next.
