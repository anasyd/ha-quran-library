# Quran Library for Home Assistant

Browse [MP3Quran](https://mp3quran.net/) from a Home Assistant sidebar panel. Search reciters in Arabic or English, choose a recitation, and find surahs by name or number. Play in your browser or send a stream to a Home Assistant media player. Administrators can save a single MP3 or the available chapters of a complete recitation to a Home Assistant media folder.

No account, API key, voice model, or Music Assistant installation is required. This is an independent Home Assistant integration. It uses [MP3Quran’s public API](https://docs.mp3quran.net/play-audio). The first catalogue load and uncached recordings require internet access.

For the experimental Python speaker queue, see the [design](docs/PLAYBACK.md) and [test results and limitations](docs/VALIDATION.md).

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
- **Save** writes to the server. Only HA administrators see the save controls. **Download all surahs** can use several GB. One job runs at a time and continues if you leave the page. Stop takes effect after the current file. To resume after a restart or download error, start the job again. Existing files with the same generated name are skipped.
- Saved files live in the selected directory under `Quran/`. For example, choosing `/media` saves files under `/media/Quran`. The directory must be writable. The downloader keeps 256 MiB free, checks length and SHA-256 when supplied, and publishes completed files only. The original tags are preserved. Previous downloads with different filenames may produce duplicates.
- The panel and voice integration prefer saved recordings. You can also open them in **Media → My media**.
- To change the download directory, remove and re-add the integration. Removing the integration leaves your downloads in place.

## Favourites and listening history

Tap the heart beside a reciter. To choose a specific recording, open the reciter, choose the narration and mark it as a favourite. If already marked, remove the heart and add it again on the preferred recording. History lets you replay or clear up to 100 recent requests. Browser playback is recorded after playback starts. For speakers, a successful Home Assistant service call counts as a play even if the speaker later fails to stream.

Administrators share a household profile. Other users have individual profiles. Profiles persist in Home Assistant storage across restarts. Clearing history removes the recent reciter preference and keeps favourites. Plays outside the panel and connected voice client are not imported.

The optional custom Cactus Needle client on the test system uses the household profile for explicit surah requests. It selects a named reciter first, then a sole favourite, then the last played favourite if several are marked. Without favourites it uses the last reciter. If no preference is available, the client falls back to its existing Music Assistant search. Installing this panel alone does not modify Home Assistant Assist.

## Music Assistant

Point its [Local Files provider](https://www.music-assistant.io/music-providers/local-files/) at the same Quran directory and sync the library. On HAOS, check whether the Music Assistant app can see the selected folder. With Docker, mount the same host folder into both containers. For example, mount `/srv/media:/media` in Home Assistant and `/srv/media/Quran:/media/quran:ro` in Music Assistant. Use `/media/quran` for the provider in that example. This integration does not change player settings or trigger library scans.

## Privacy and scope

The server queries the catalogue and requested recordings. Playback also connects the browser or selected player to the audio host. No recordings, account credentials or private HA configuration are bundled. Saved media is accessible according to your server's media permissions. Respect the recording provider's terms. Recordings belong to their respective rights holders.

## Development

Run `python3 tests/live.py` with aiohttp and requests installed to check the current catalogue and one temporary MP3 download. Run `python3 tests/panel.py` with Playwright Chromium installed for mobile and desktop UI tests using simulated HA responses. No real speaker is controlled by these tests.

## License and attribution

The software is available under the [MIT License](LICENSE). The recitations and catalogue come from [MP3Quran](https://mp3quran.net/). The reciters are credited in the panel. See the [attribution notice](NOTICE) and [MP3Quran's permissions](https://www.mp3quran.net/eng/contact-us) for the recordings.

## Listening in 0.3.1

Open a reciter, pick the narration and choose **Download all surahs**, or use the download arrow on one row. Downloads require admin access and a configured Home Assistant media directory. The status shows the current surah and completed count. Stop finishes the current file. A subsequent download skips completed files. **Downloads** lists recordings saved by this integration on this server.

Load the catalogue online once. Home Assistant keeps it across restarts. Use the refresh icon on Reciters as an administrator for an updated directory. Playing an indexed download uses the local file first, including for the integration’s voice playback. Unsaved tracks need MP3Quran. Offline use requires a reachable local HA address and a speaker able to fetch HA media. Saving to one HA instance does not copy files to other installations.

The panel prefers a single available Music Assistant player. Explicit choices, including browser playback, are remembered per browser. With several Music Assistant players choose the intended room. The output selector transfers the current recording. A speaker needs seek support and position reporting for accurate handoff. The browser advances through a queue automatically. Use the playlist icon beside a surah to create a named list or add to an existing one. Playlists and resume position belong to the current HA user in this browser. Reloading restores the selection ready to resume. Closing the tab ends browser playback.

### Hall resume card

Register the following JavaScript module in dashboard resources, then place the card on a view. Match the version to the installed integration.

    /quran-library-assets/panel.js?v=0.4.0b2-reconnect1

    type: custom:quran-resume-card

The card shares the library player in the same window. With no saved selection it offers the latest item from the profile history. It does not monitor unrelated media or transfer playback across browsers.

### Continuous playback

Starting a surah from a reciter queues that narration in order. A playlist or a Downloads group uses only the entries in that list, so a single saved file stops at the end. Music Assistant gets one upcoming recording at a time. Keep the library or the dashboard player open to schedule subsequent tracks. Direct speakers without a queue rely on a playing-to-idle transition near the known end time. If neither position nor duration can be determined reliably, use Next. A switch to an output without seeking asks before restarting.

The book icon on the dashboard opens the reciter at the current surah. The download index is stored in the browser per user and rechecked after downloads and on opening Downloads after 30 seconds. Audio stays in the HA media folder.

In v0.3.1, Music Assistant Autoplay is a separate per-player setting. It can append similar tracks after the selected queue runs out. For strict recitation order and a clean stop at the end of a playlist or Downloads group, turn off Autoplay for that player. This affects other music played through that Music Assistant player too. Version 0.3.1 leaves that setting alone.

Starting in development build 0.4.0b2 the server queue temporarily turns off the selected player's Music Assistant Autoplay switch when available and enabled. It restores the switch on release. The account starting playback needs permission to control this switch. Check the setting after a power failure or forced restart.
