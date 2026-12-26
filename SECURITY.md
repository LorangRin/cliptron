# Security

## Report a problem

Please do not open a public issue. Use the
[private report form](https://github.com/LorangRin/cliptron/security/advisories/new) and include
the version, the steps to reproduce the problem, and what an attacker could do. We aim to answer
within a week.

Only the latest release gets security fixes.

## What Cliptron protects against

- **Requests to your private network (SSRF).** Links are checked first. All traffic from yt-dlp,
  ffmpeg and aria2c then goes through a local proxy that resolves each name itself and connects
  only to public addresses. This also covers redirects and DNS changes.
- **Unsafe filenames and paths.** Titles are cleaned before they become filenames, and files are
  only served from the download folder.
- **Other websites using your browser.** Requests that change something are refused if they come
  from another site.
- **Password guessing and overuse.** Failed logins and downloads are rate limited.
- **A break-in through a video site.** The app runs as an unprivileged user without Linux
  capabilities. The container starts as root only to fix folder permissions and update yt-dlp.

## What you need to do

- Set a login before others can reach Cliptron. There is none by default.
- Use HTTPS on the internet. Basic authentication does not encrypt the password by itself.
- Protect `config/cookies.txt` like a password.
- Keep `ALLOW_PRIVATE_NETWORKS` off.

With `AUTO_UPDATE_YTDLP=true`, the container installs the newest yt-dlp from PyPI at each start.
Set it to `false` if you prefer to use only the version built into the image.
