# Playback development build 0.4.0b2

This is a local development build. [Playback plan](PLAYBACK.md) covers the full target. The [panel](panel-plan.md), [voice](voice-plan.md) and [Sendspin](sendspin-plan.md) plans contain separate acceptance criteria.

## Before implementation

The existing listening, offline lookup and Chromium suites passed. The disposable HA Core probe verified service context, media flags, state events and Store persistence. Separate probes checked the Assist intent interface and paired Sendspin clients. The latter exposed truncated startup audio. The prototype now primes the stream with silence and drains the end before closing.

## Implemented and exercised

| Path | Evidence | Remaining boundary |
| --- | --- | --- |
| Python queue | tests/engine_core.py registered the WebSocket command in HA Core and tested reads and stale writes. Simulated services exercised two speakers, permissions, conflicting ownership, partial start cleanup, seek, early stop, natural advance, repeat count, stop after, sleep expiry, takeover and paused restore. | Real player states, timing and media IDs vary. One engine lock serialises commands across profiles. |
| Local playback | tests/offline.py used a stale catalogue, local files and a generated MP3 without a network. | Duration uses optional Mutagen in the executor or player metadata. Without duration the coordinator treats idle as an interruption. |
| Panel and resume card | Chromium ran server_panel, panel, navigation, player and routing with simulated HA responses. | The browser remains a local renderer. Named group editing and volume are API only. A real browser connected to the new Core build still needs testing. |
| Assist | tests/voice_test.py used Hassil and HA intent dispatch with fixture speakers. | Authenticated English play, pause, resume, stop, next and previous. Other languages, real satellites, further voice commands and multi-turn questions remain open. |
| Sendspin | tests/sendspin_probe.py exercised the optional prototype with FFmpeg and two encrypted loopback clients, including cancellation and replay. Each received 40 matching timestamped packets comprising 192,000 PCM bytes. | No physical drift measurements, discovery, pairing UI or integration with the HA coordinator. A server must already own the group. |

Speaker queues hold track references. A generation guard rejects events from a previous queue. The first speaker supplies the end signal. A confirmed near-end idle can advance the queue. Pause, an unconfirmed finish or conflicting media cannot. Session checkpoints run every minute while playing and flush on unload. Restored sessions wait for an explicit resume. Admin accounts share the household session and other users have separate sessions. Existing browser playlists are imported with collision handling. Treat those imports as a data migration when testing on a shared device.

## Before release

1. Back up the configuration and media catalogue. Use a disposable HA instance first. Install the component directory, and optionally copy custom_sentences/en/quran_library.yaml into the matching HA config path. Restart and load the panel. If the dashboard card is registered manually, match its module URL to /quran-library-assets/panel.js?v=0.4.0b2.
2. Play a saved recording with the WAN disconnected, close the initiating tab, verify the next recording on a second authenticated device and compare elapsed time. Test a long chapter, sleep expiry, stop, a restart and explicit resume.
3. Compare the direct Echo Pop endpoint with Music Assistant. Check the actual track after chapter 1, with autoplay on and off. Verify replacement does not interrupt unrelated playback. Unsupported seeking must fail before stopping the original player. A time-offset streaming fallback is still under evaluation.
4. Verify satellite authentication and room resolution. Test tablets leaving and rejoining, compare acoustic offsets and drift, and measure CPU, RSS and event-loop delays on the 4 GB laptop. Ordinary multi-output dispatch offers no clock synchronization.
5. Validate rollback in the disposable instance by restoring the previous component, dashboard resource URL and configuration backup. Remove only the newly added sentence file if it was installed. Preserve downloaded MP3s. Keep the live servers on the existing release until validation completes.

## test host trial on 22 December 2026

The HA test instance was backed up and restarted with 0.4.0b1. A temporary in-process test used a separate session with two allowlisted playback targets, system service context, and no user history writes. It exercised the real queue and speaker services. User permissions and panel WebSocket dispatch were tested separately in the isolated Core suite.

- The network-isolated catalogue contained 114 chapters. The saved Abdulaziz Alturki Al-Fatihah measured 45.56 seconds locally.
- Music Assistant reported playing at five seconds. A seek to 41 seconds reached 43 seconds after two seconds. Playback advanced to index 1 and reported three seconds elapsed there. The queue used two copies of the same download to avoid playing unrelated material. Verify distinct chapters separately.
- The direct ESPHome player reported playing after five seconds and lacks SEEK. The test stopped playback before completion on this endpoint.
- Both endpoints refer to one physical Echo Pop. This tests device state, without acoustic confirmation or multiroom sync. The HAOS laptop was unchanged.

## 0.4.0b2 follow-up on the test host

Music Assistant searched for similar tracks five seconds after the first chapter started. At the end it went directly to a library track, skipping the idle signal the coordinator expected. The player-specific Autoplay switch was on.

The adapter now finds the Music Assistant queue switch by device, suspends enabled Autoplay during library playback and restores it on release. This revises the initial design. The caller needs permission to control the switch. A forced Core termination can leave it off. Normal stop and interruption are covered by tests. Other players and initially disabled switches are left alone.

A temporary service fixture checked the physical Echo Pop through Music Assistant using a two-track queue and no seek. The local Al-Fatihah started at 23:03:03 UTC and the next playback request occurred at 23:03:51. Both HA and the engine reported playing at index 1 with Al-Baqarah (002.mp3), duration 7,834 seconds. The switch returned to on after stop. The fixture used a restricted system call for the switch. Authenticated switch control was tested separately in HA Core. The live run measured state and metadata, without acoustic verification.

## Queue ownership acceptance test

Use continuous playback and turn repeat and stop-after off. Start each row afresh. Test both the panel and Hall card, including navigation from a second tab signed in to the same profile.

| Start from | Previous from 2 | Next from 2 |
| --- | --- | --- |
| Full narration, including after filtering to 2 | 1 | 3 |
| Playlist 67, 2, 36, 2 | 67 at first occurrence, 36 at second | 36 at first occurrence, end at second |
| Downloads group containing 2 and 67 | First item boundary | 67 |
| Music Assistant directly | MA queue | MA queue |

Verify a locally available recording still follows its originating list. A missing download must report a failure without reaching the audio server. When MA reports playing, idle, then playing within a few seconds of starting, the session should remain active and MA Autoplay should stay disabled until release. Verify an actual external track takeover releases the session. Record physical results before tagging a release.
