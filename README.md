# Cliptron

[![CI](https://github.com/LorangRin/cliptron/actions/workflows/ci.yml/badge.svg)](https://github.com/LorangRin/cliptron/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Cliptron is a video downloader that you run on your own computer or server. Paste a link, pick a
quality, and save the file. The only thing you need to install is Docker.

> [!IMPORTANT]
> Use Cliptron only for videos you own, have permission to save, or that are licensed for
> download, such as Creative Commons. You are responsible for following the terms of the sites
> you use and your local copyright law. Cliptron does not bypass DRM.

![Choosing a quality](docs/screenshots/quality.png)

| Live progress | On a phone, in dark mode |
| --- | --- |
| ![Live progress](docs/screenshots/progress.png) | <img src="docs/screenshots/mobile-dark.png" alt="Dark mode on a phone" width="260"> |

<sub>Screenshots show Big Buck Bunny, (c) Blender Foundation, CC BY 3.0.</sub>

## Features

- Video up to 2K (1440p), 1080p, 720p and 480p as MP4, or audio as MP3 or M4A
- Shows only the qualities that a video really has, with the expected file size
- Long videos: downloads run in the background, go straight to disk and have no time limit
- Fast: downloads several pieces of a video at the same time
- Retries after connection problems, and resumes after a restart
- Live percent, speed, time left and size
- History page, and automatic removal of old files
- Optional login, rate limits, and protection against requests to your private network
- Runs on amd64 and arm64: PCs, servers, Apple silicon Macs and Raspberry Pi (64-bit)

## Quick start

You need [Docker](https://docs.docker.com/get-docker/) with Docker Compose v2 (the
`docker compose` command).

```bash
git clone https://github.com/LorangRin/cliptron.git
cd cliptron
docker compose up -d
```

Open <http://localhost:8080>. The first start builds the image, which takes a few minutes.
Finished files are also in the `downloads` folder.

> [!WARNING]
> Cliptron has no login until you set one. Before you put it on a server that others can reach,
> set `BASIC_AUTH_USER` and `BASIC_AUTH_PASSWORD`, and use HTTPS through a
> [reverse proxy](#reverse-proxy).

### Use a published image

Each release is published to the GitHub Container Registry. To use it instead of building, create
a `.env` file with this line:

```ini
CLIPTRON_IMAGE=ghcr.io/lorangrin/cliptron:latest
```

Then run `docker compose pull && docker compose up -d`.

## Configuration

Every setting is optional. Copy the example file, edit it, and apply the changes:

```bash
cp .env.example .env
docker compose up -d
```

| Variable | Default | Description |
| --- | --- | --- |
| `PORT` | `8080` | Port to open Cliptron on. `127.0.0.1:8080` allows only this machine. |
| `DOWNLOAD_DIR` | `./downloads` | Folder on your machine for finished files. |
| `MAX_CONCURRENT_JOBS` | `2` | Videos that download at the same time (1 to 32). |
| `CONCURRENT_FRAGMENTS` | `8` | Pieces of each video that download at the same time (1 to 64). |
| `USE_ARIA2C` | `false` | Download with aria2c instead of yt-dlp's own downloader. |
| `FILE_RETENTION_HOURS` | `72` | Delete finished files after this many hours. `0` keeps them. |
| `MAX_QUALITY` | `1440` | Highest quality to offer: `1440`, `1080`, `720` or `480`. |
| `AUTO_UPDATE_YTDLP` | `true` | Update yt-dlp each time the container starts. |
| `BASIC_AUTH_USER` | empty | Login name. Set it together with the password. |
| `BASIC_AUTH_PASSWORD` | empty | Login password. |
| `RATE_LIMIT_PER_MINUTE` | `30` | Fetches and new downloads per minute for each visitor. `0` is no limit. |
| `ALLOWED_SITES` | empty | Sites that can be used, separated by commas. Empty means the [supported platforms](#supported-platforms). `*` means every site that yt-dlp supports. |
| `ALLOW_PRIVATE_NETWORKS` | `false` | Allow links to private addresses. This turns off the SSRF protection. |
| `PUID`, `PGID` | `1000` | User and group that run Cliptron and own the files. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Address of your reverse proxy. See [below](#reverse-proxy). |
| `TZ` | `UTC` | Time zone of the container. |
| `CLIPTRON_IMAGE` | empty | Published image to use instead of building. |

### Supported platforms

These work without any settings:

- **Video:** YouTube, TikTok, Instagram, Facebook, X, Twitch, Dailymotion, Bluesky, Rumble,
  Streamable, Loom, TED, Internet Archive and Wikimedia Commons
- **Audio:** SoundCloud and Bandcamp
- **Only with [cookies](#videos-that-need-a-login):** Vimeo and Reddit

Paste the link of one public video. Posts with several videos, playlists and channels are not
supported yet. Sites change often, so one can stop working until yt-dlp is updated. Restart the
container to update it.

### Videos that need a login

Some videos are age restricted or only for signed-in users. Export your browser's cookies in
Netscape format, save the file as `config/cookies.txt`, and try again. No restart is needed. The
yt-dlp wiki explains
[how to export YouTube cookies](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies).

Treat this file like a password. A site can also block an account that downloads a lot, so avoid
using your main one.

## Reverse proxy

Set these in `.env`, so that only the proxy can reach Cliptron and rate limits see the real
visitor:

```ini
PORT=127.0.0.1:8080
FORWARDED_ALLOW_IPS=172.16.0.0/12
```

The second line covers Docker's usual network addresses, because the proxy's requests arrive
through Docker. It is only safe together with the first line.

**Caddy** gets an HTTPS certificate by itself:

```caddy
videos.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

**Nginx:**

```nginx
server {
    listen 443 ssl;
    http2 on;
    server_name videos.example.com;

    ssl_certificate     /etc/letsencrypt/live/videos.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/videos.example.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # Live progress and large files
        proxy_buffering off;
        proxy_read_timeout 1h;
        proxy_send_timeout 1h;
    }
}
```

## Update

If a site suddenly stops working, a new yt-dlp version usually fixes it. Restart to get it:

```bash
docker compose restart
```

To update Cliptron itself:

```bash
git pull && docker compose up -d --build
```

With a published image, use `docker compose pull && docker compose up -d` instead. Your history
and files are kept.

## Troubleshooting

Start with the log: `docker compose logs -f`

| Problem | What to do |
| --- | --- |
| "The site refused the download" | Run `docker compose restart` to update yt-dlp. |
| "The site thinks this server is a bot" | Common on rented servers. Add [cookies](#videos-that-need-a-login), or run Cliptron at home. |
| "This site is not enabled" | Add it to `ALLOWED_SITES`. |
| Port 8080 is already in use | Set another `PORT` in `.env`. |
| "cannot write to the download folder" | On Linux, set `PUID` and `PGID` to the numbers that `id` prints. Network drives may need their own permissions. |
| The container keeps restarting | A setting in `.env` is probably wrong. The last lines of the log name it. |
| Progress does not move behind a proxy | Turn off buffering, as in the Nginx example. |
| "The disk is full" | A download needs about twice the size of the video while it is being finished. |
| "The download process stopped unexpectedly" | The machine probably ran out of memory. Lower `MAX_CONCURRENT_JOBS`. |
| Downloads are slow | Try a higher or lower `CONCURRENT_FRAGMENTS`. Too many can make a site slow you down. |

## FAQ

**Why is there no 4K?** The limit is 2K for now, to keep files and download times reasonable.

**Why does the video not play in my player?** Up to 1080p, Cliptron saves H.264, which plays
almost everywhere. If a site has no H.264 version, as on some Instagram reels, Cliptron converts
the video, which can take a while for long ones. YouTube offers 1440p only as AV1 or VP9, which older devices may not play. Use
[VLC](https://www.videolan.org/) or choose 1080p.

**Should I use aria2c?** Usually not. In our YouTube tests the built-in downloader was faster. It
can help on other sites that limit the speed of each connection.

**Does it work with other sites?** Yes, see [supported platforms](#supported-platforms). Set
`ALLOWED_SITES` to add a site, or to allow fewer.

**What happens if I close the browser?** Downloads continue on the server.

**What if the container restarts during a download?** The download resumes by itself.

**Is anything sent to a third party?** Cliptron contacts the video site, and PyPI for yt-dlp
updates. Your browser loads thumbnails from the video site. There is no tracking.

**Is there an API?** The web page uses a small JSON API, described at `/api/openapi.json`. It may
change before version 1.0.

## Roadmap

1. Subtitles: download them, or embed them in the MP4
2. Batches and playlists: paste several links or a whole playlist
3. More sites: automatic tests for each site
4. Stable API with access tokens and webhooks
5. Browser extension: send the current tab to your server
6. Smaller items: 4K, choice of codec, trimming, folders for each channel, notifications

Ideas and votes are welcome in the [issues](https://github.com/LorangRin/cliptron/issues).

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for the setup and project structure, and
[docs/TESTING.md](docs/TESTING.md) for tests with real videos.

## License

[MIT](LICENSE). Cliptron relies on [yt-dlp](https://github.com/yt-dlp/yt-dlp),
[FFmpeg](https://ffmpeg.org/), [aria2](https://aria2.github.io/) and [Deno](https://deno.com/),
which have their own licenses. It is not affiliated with YouTube or any other site.
