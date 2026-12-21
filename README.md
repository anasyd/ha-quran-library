# Quran Library for Home Assistant

Browse [MP3Quran](https://mp3quran.net/) from a Home Assistant sidebar panel. Search reciters in Arabic or English, choose a recitation, and find surahs by name or number. Play in your browser or send a stream to a Home Assistant media player. Administrators can save a single MP3 or the available chapters of a complete recitation to a Home Assistant media folder.

No account, API key, voice model, or Music Assistant installation is required. This is an independent Home Assistant integration. It uses [MP3Quran’s public API](https://docs.mp3quran.net/play-audio). The catalogue and streams require internet access.

## Install with HACS

1. Open HACS, select the three-dot menu, then **Custom repositories**.
2. Add `https://github.com/anasyd/ha-quran-library` as an **Integration**.
3. Search HACS for **Quran Library**, download it and restart Home Assistant.
4. Open **Settings → Devices & services → Add integration → Quran Library**.
5. Select a Home Assistant media directory for downloads, or choose **Streaming only**. Refresh your browser and open **Quran Library** in the sidebar.

## Manual install

Download the release archive. Extract it into your Home Assistant configuration directory. Check that `custom_components/quran_library/manifest.json` is directly under that directory. Restart and follow steps 4 and 5 above.

## Listen and save

- Choose a reciter, then a recording from the drop-down. Only available surahs appear. Try searching for `Alturki` and then `2`.
- Choose **This browser** or an available player with play-media support. The browser or speaker must be able to fetch a remote HTTPS MP3. Some players do not accept direct streams. Use the browser controls if your browser blocks autoplay.
- **Save** writes to the server. Only HA administrators see the save controls. **Save full recitation** can use several GB. One job runs at a time and continues if you leave the page. Stop takes effect after the current file. To resume after a restart or download error, start the job again. Existing files with the same generated name are skipped.
- Saved files live in the selected directory under `Quran/`. For example, choosing `/media` saves files under `/media/Quran`. The directory must be writable. The downloader keeps 256 MiB free, checks length and SHA-256 when supplied, and publishes completed files only. The original tags are preserved. Previous downloads with different filenames may produce duplicates.
- For offline playback use Home Assistant **Media → My media** or Music Assistant. The panel's Play button always streams from the source.
- To change the download directory, remove and re-add the integration. Removing the integration leaves your downloads in place.

## Music Assistant

Point its [Local Files provider](https://www.music-assistant.io/music-providers/local-files/) at the same Quran directory and sync the library. On HAOS, check whether the Music Assistant app can see the selected folder. With Docker, mount the same host folder into both containers. For example, mount `/srv/media:/media` in Home Assistant and `/srv/media/Quran:/media/quran:ro` in Music Assistant. Use `/media/quran` for the provider in that example. This integration does not change player settings or trigger library scans.

## Privacy and scope

The server queries the catalogue and requested recordings. Playback also connects the browser or selected player to the audio host. No recordings, account credentials or private HA configuration are bundled. Saved media is accessible according to your server's media permissions. Respect the recording provider's terms. Recordings belong to their respective rights holders.

## Development

Run `python3 tests/live.py` with aiohttp and requests installed to check the current catalogue and one temporary MP3 download. Run `python3 tests/panel.py` with Playwright Chromium installed for mobile and desktop UI tests using simulated HA responses. No real speaker is controlled by these tests.

## License and attribution

The software is available under the [MIT License](LICENSE). The recitations and catalogue come from [MP3Quran](https://mp3quran.net/). The reciters are credited in the panel. See the [attribution notice](NOTICE) and [MP3Quran's permissions](https://www.mp3quran.net/eng/contact-us) for the recordings.
