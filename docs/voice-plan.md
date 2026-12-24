# Native Assist playback plan

A Home Assistant Assist satellite or chat client can start and control a Quran queue with the dashboard closed. Playback uses the existing local-file-first media resolver and continues through the selected recitation in chapter order.

## Assist entry point

Register Quran-specific Home Assistant intent handlers and ship example sentence YAML for the documented `custom_sentences/<language>/` directory. Cover play by name, number, reciter, room and playlist, current reciter, continue, skip, pause, seek, repeat, sleep, transfer and groups. Start with explicit phrases such as “play surah Yasin by Mishary in the kitchen” and “next Quran surah in the kitchen”. Keep Quran identifiers in transport commands so regular Assist media utterances retain their meaning. Verify English and Arabic templates with the corresponding Assist pipeline languages. Register handlers once during integration setup and look up the current loaded entry when handling a request so reloads and unavailable entries are safe. Validate registration and context fields against the minimum supported HA version. [Custom sentences](https://www.home-assistant.io/voice_control/custom_sentences/) · [HA Core intent API](https://github.com/home-assistant/core/blob/dev/homeassistant/helpers/intent.py)

Route intents through one playback controller. See [PLAYBACK.md](PLAYBACK.md) for the shared coordinator contract. The existing Cactus adapter, `lib.voice(title, artist, player, context, explicit=...)` is a compatibility adapter for connected voice clients. Preserve its explicit player argument, conservative non-explicit matching, and current return contract, including `None` and `ReciterPrompt`. Any later LLM tool should invoke the same controller with HA-provided request context and narrowly typed inputs. [Home Assistant LLM API](https://contributors.home-assistant.io/core/internals/llm-api/)

Copy `custom_sentences/en/quran_library.yaml` to `<HA config>/custom_sentences/en/` and reload the conversation agent. The initial handlers cover English play by chapter and optional reciter, plus pause, resume, stop, next and previous. For an authenticated deployment, expose the desired media players to Assist and assign them to Home Assistant areas. Say the room or speaker name explicitly when opening Assist on a client without an area. The handlers accept an optional room-to-speaker mapping and default supplied by the integration, with configuration UI left to a later slice. The rest of the voice commands and the Arabic pipeline are follow-on work.

## Speaker routing and permissions

Resolve an explicit named room or speaker first. For implicit routing, use the originating satellite's registered device area. Within an area, use its configured preferred speaker or the single eligible available speaker. In Automatic mode prefer the room's Music Assistant endpoint, then its verified direct counterpart. Apply the same Standalone and MA-only routing modes as the panel. For an authenticated client without an area, use an opted-in default speaker. Ask where to play when the route is ambiguous or missing. If the user names an unavailable room or speaker, ask for another target. Use stable registry IDs for saved assignments and current entity IDs for dispatch. [HA Core Assist conversation agent](https://github.com/home-assistant/core/blob/dev/homeassistant/components/conversation/default_agent.py)

Require admin configuration for speaker mappings, household defaults and trusted satellites. Filter candidates to configured or Assist-exposed, controllable media players with the required capabilities. For an authenticated user, resolve the real user from the HA context and check entity control permissions before offering a target and before dispatch, including each queue advance. Pass the original context into media services. The initial handlers require an active authenticated HA user. The disposable Core probe confirms the intent receives a device ID. A future trusted-satellite policy must also verify that the pipeline supplies trustworthy device identity and must restrict anonymous playback to the assigned speaker. Keep catalogue administration, downloads, and profile changes outside the voice command set. [Home Assistant permissions](https://contributors.home-assistant.io/core/internals/permissions/)

## Preferences and clarification

Use the existing `Listening` store and the panel's profile convention. Administrators use the household profile and other authenticated users use their own ID. A future trusted-satellite policy may use the household profile when enabled. Record successfully dispatched starts and advances once per item. Keep catalogue and profile storage readable across upgrades.

Build on `pick()` and the existing Arabic, transliteration, numeric and fuzzy chapter matching. An explicit reciter takes priority. Otherwise use existing favourite and recent-history precedence. Ask for a reciter when preferences are empty, ambiguous or unavailable for that chapter. Ask for the chapter number when the closest matches are too close. Supply a filtered choice when room or speaker resolution is ambiguous. Resolve every input before mutating queue state or sending a media action.

Start with prompts that let the user repeat a complete request. Add short follow-up answers only where the HA conversation agent and pipeline reliably carry conversation state across turns. For that path, bind expiring pending requests to the conversation ID, user or trusted device, and integration entry. Recheck catalogue, target and permissions on reply. Clear pending state after completion, cancellation or a superseding request. [HA Core Assist conversation agent](https://github.com/home-assistant/core/blob/dev/homeassistant/components/conversation/default_agent.py)

## Server-side queue

1. Build a finite sequence of recording code and chapter number pairs from the matching recitation. Start with the requested chapter and include only subsequent available chapters for that recording. Resolve the media ID or stream URL when dispatching each item through the shared local-first resolver.
2. Own one session per listening profile in the shared coordinator. Reserve each output for one session and reject conflicts. Serialize commands and state-event advancement per session and give each playback attempt a generation ID. Invalidate stale callbacks on replacement, stop, and external playback. Use the same queue state for native Assist, the library panel and the Hall card.
3. Start with an explicit `play_media` call. For Music Assistant, verify whether its native enqueue and queue status can establish track ownership and reliable advancement. For direct speakers, advance on a verified completion transition for the current item. Require evidence from player state, media identity and position or duration. Where the player lacks reliable completion telemetry, support manual Next. A pause, disconnected device, unknown state, external source change or failed dispatch must never be treated as completion. Exhaustion stops dispatching and leaves the player's separate autoplay settings under user control.
4. Commit cursor advancement after the accepted service call. Keep the failed item available for retry without silently skipping. Treat an uncertain service outcome as requiring state reconciliation before retry. Persist the session checkpoint in versioned HA Store, flush it and clear listeners and timers on unload. Restore paused and reconnect only to confirmed matching media after restart. [Home Assistant media player integration](https://www.home-assistant.io/integrations/media_player/)

## Regression and acceptance coverage

| Area | Cases |
| --- | --- |
| Intent matching | English and Arabic pipelines, chapter number and transliteration, explicit reciter and area, scoped transport commands, unrelated Assist commands |
| Preferences | Explicit reciter precedence, favourite/history precedence, absent or ambiguous preferences, unavailable chapters, existing profile storage, compatibility calls to `lib.voice` |
| Routing | Explicit room overrides source area, satellite defaults, chat without device ID, multiple candidates, unavailable or removed speaker, media player capabilities |
| Permissions | Admin and non-admin profile separation, denied or unexposed targets, trusted and unknown satellites, revoked permissions before advance, reload and unload |
| Clarification | Multiple chapter, reciter or speaker candidates leave playback and history intact, complete repeated request works, optional follow-up state expires and cannot cross conversations |
| Queue | Dashboard closed, local-first and online fallback, finite ordering, conflicting output reservations, independent profile sessions, simultaneous Next and completion, stale events, replacement, pause, manual stop, disconnect, external playback, dispatch failure and retry |
| Existing behavior | Browser queue and speaker handoff, playlists and Downloads groups, WebSocket profiles, MA autoplay preference |

Verify the baseline repository tests before implementing. Add targeted tests for resolver, authorization and lifecycle, then exercise typed Assist and a real satellite with Music Assistant and a direct media player. Close the dashboard during each end-to-end queue test.

Run `python3 tests/voice_test.py --bundle` to emit the isolated test script, then pass it to the Home Assistant Core image's Python over standard input. The test uses Hassil to check sentence recognition and HA Core's intent dispatcher with fixture players.
