# ShortsCheck v0.1

A local quality gate for short-form video exports. Drop a finished render into your export folder and watch mode checks its metadata and updates a spreadsheet-friendly CSV. Nothing uploads; original videos are not edited or deleted.

## Start on Windows

Requires **Python 3.10+** and **FFmpeg** (specifically the **ffprobe** command). Open PowerShell in the extracted folder and check:

```powershell
py --version
ffprobe -version
```

If either command is missing, install [Python](https://www.python.org/downloads/) or [FFmpeg](https://ffmpeg.org/download.html) and make sure its executable is on PATH. Reopen PowerShell after changing PATH.

**Scan your export folder once:**
```powershell
py shortscheck.py "C:\Users\You\Videos\Exports"
```

**Automatically check new or changed videos while this is running:**
```powershell
py shortscheck.py "C:\Users\You\Videos\Exports" --watch --max-seconds 35
```

Replace the example path with your folder. Leave PowerShell open while exporting; stop with Ctrl+C. Files must have the same size and modification timestamp on two consecutive scans before they are checked. If your exporter pauses mid-file for longer than this, you may see a temporary error; the file is rechecked when it changes. You can increase the polling interval with `--interval 15`.

Open **shortscheck-report.csv** in the export folder to see results. Close the CSV while the checker is updating it, in case your spreadsheet program locks the file. For Mac/Linux, use `python3` instead of `py`.

## Checks and limits

Targets: 9:16 displayed aspect ratio (rotation metadata considered), at least 1080 × 1920, no more than 60 seconds by default, MP4/H.264 video with an AAC audio stream. These are editing targets, not a statement of YouTube's upload or Shorts rules. Frame rate is reported for reference. Add `--allow-silent` for a deliberately silent video. Video files are read as metadata only: PASS does not prove the whole file decodes, the audio is audible, or captions are readable. This version doesn't check overlays or upload to YouTube.

Supported input extensions: MP4, MOV, M4V, WebM and MKV. Folder scan is nonrecursive. The report replaces the last report at that path. Exit code: 0 for a clean batch, 1 for a batch with any REVIEW/ERROR, 2 for setup or report errors.

## Develop and test

No Python packages are needed. Run `python -m unittest discover -s tests -v`. Install FFmpeg to run end-to-end tests with generated media. Before publishing a repository, choose a license and add your copyright notice. No channel assets are included.
