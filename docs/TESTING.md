# Testing with real videos

Automatic tests never contact a video site. Do these checks by hand before a release. All the
videos have a Creative Commons license.

Start with a clean build:

```bash
docker compose up -d --build
docker compose logs -f
```

| Test | Video | Choose |
| --- | --- | --- |
| Short | [Big Buck Bunny](https://www.youtube.com/watch?v=aqz-KE-bpKQ) (10:35) | 480p, then MP3 |
| 1440p | [Big Buck Bunny](https://www.youtube.com/watch?v=aqz-KE-bpKQ) (10:35) | 2K |
| Over 2 hours | [Business Analytics Full Course](https://www.youtube.com/watch?v=_Dcmk9mEP9s) (2:13:51) | 1080p |

If a video is gone, search YouTube with the filters "Creative Commons" and "Over 20 minutes".

## What to check

**Short video**

1. Fetch shows the title, thumbnail, duration and qualities within a few seconds.
2. The percentage, speed and time left change while it downloads.
3. "Save file" saves a file that plays with sound.
4. "Delete" on the History page also removes the file from `downloads`.

**1440p video**

1. No quality above 2K is offered, although the video exists in 4K.
2. The file really is 1440p and has sound:

   ```bash
   docker compose exec cliptron sh -c \
     'for f in /downloads/*1440p*.mp4; do ffprobe -v error -show_entries stream=codec_name,width,height -of compact "$f"; done'
   ```

   Expect `width=2560|height=1440` and an `aac` line.

**Over 2 hours**

1. Close the browser tab during the download, then open it again. The progress is still correct.
2. Run `docker compose restart` at about 50%. The job resumes and finishes.
3. Video and audio have the same length, about 8031 seconds:

   ```bash
   docker compose exec cliptron sh -c \
     'for f in /downloads/Business*.mp4; do ffprobe -v error -show_entries stream=codec_type,duration -of compact "$f"; done'
   ```

**Errors**

1. `http://192.168.1.1/` and `https://example.com/` are refused with a clear message.
2. A playlist link says that playlists are not supported yet.

## Results for 0.1.0

Measured on 26 December 2026 on an Apple silicon Mac with Docker Desktop, with default settings
and yt-dlp 2026.12.12. Times include reading the page and merging, and depend on your connection.

| Download | Size | Time |
| --- | --- | --- |
| Big Buck Bunny, 1440p (at the same time as MP3) | 337 MB | 15 s |
| 2:13:51 course, 1080p | 267 MB | 24 s |
| 2:13:51 course, MP3 (mostly conversion) | 193 MB | 93 s |

One earlier run of the 1080p course was much slower because the connection to YouTube stalled. It
still finished with a complete file.
