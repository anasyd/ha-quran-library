# Standalone Sendspin playback

Run a separate asyncio process for the Quran Library. It takes a resolved recitation file or URL and an explicit list of Sendspin player IDs. For the first implementation, support one playback session containing one fixed group. Keep the group and its playback state in the standalone process.

## Dependencies and playback

- Pin `aiosendspin[server]==14.0.0` in an isolated Python 3.12+ environment. A read-only check of the test host Music Assistant container confirmed that it uses aiosendspin 14.0.0 and ships FFmpeg 9.0.3. Install and probe FFmpeg separately on the standalone host. Smoke-test codec negotiation with the deployed clients before settling the available output codecs. [aiosendspin release](https://pypi.org/project/aiosendspin/14.0.0/)
- Construct `SendspinServer` with its own identity, pairing store and aiohttp session. Resolve only configured players, verify connection and playback roles, and add them to a single `SendspinGroup` using `add_client` before starting its stream with `start_stream`. Use the SDK for negotiation, timestamps and per-player encoding. [Sendspin server guide](https://www.sendspin-audio.com/build/guide/server/)
- Spawn one FFmpeg process with an argument vector and pipe decoded PCM from stdout. Start with 48 kHz stereo signed 16-bit little-endian (`-vn -ac 2 -ar 48000 -c:a pcm_s16le -f s16le pipe:1`). Pass the corresponding PCM format to the stream. Accumulate complete frames, consume stderr concurrently, and feed bounded chunks through `prepare_audio`, `commit_audio`, and `sleep_to_limit_buffer`, following the installed Music Assistant provider's push-stream pattern.
- On natural EOF, check the decoder exit status, call `flush_audio()` after the final commit, and let the final scheduled audio play before stopping the group. On explicit stop or failure, stop the group promptly, cancel pending stream work and reap FFmpeg. Serialize play and stop so a retiring session cannot stop a replacement session. Check source access, missing FFmpeg, unsupported codecs, disconnections and decoder failures at the API boundary.

## Coexistence with Music Assistant

- Use a configurable LAN bind address and a separate available TCP port, with 18927 as the proposed default. When discovery is enabled, advertise the standalone instance under its own service name and actual port and path. Start with dedicated test clients configured to connect directly to the standalone endpoint.
- Keep the server identity, pairing store, player allowlist and service registration separate from Music Assistant. Avoid automatically connecting to all discovered players. Explicitly pair devices that require it with the standalone server. Record firmware and protocol compatibility per player, including any explicitly enabled legacy mode.
- Acquire playback on selected idle devices only. Fail the group start if a player is busy, missing, or refuses activation. Release playback on end, stop and failure, including partial activation. Client arbitration is authoritative during a race with Music Assistant. Treat an ownership change as a session failure in the first implementation. [Sendspin server guide](https://www.sendspin-audio.com/build/guide/server/)

## Validation

1. Start with a reference player and a local audio file. Confirm correct PCM format, audible startup, complete EOF playback, clean explicit stop and no lingering FFmpeg process or playback activation.
2. Connect two dedicated players to the same group. Play an impulse sequence for at least ten minutes. Record both outputs against one clock or use one microphone equidistant from the speakers. Compare onset and end offsets and note underruns. Use a proposed initial acceptance threshold of 10 ms maximum inter-player offset across measured impulses and 5 ms maximum change between the start and end measurements. Confirm with a recitation across both rooms.
3. With Music Assistant running, exercise concurrent playback on separate players. Then use one shared test player to verify a busy activation leaves the current session playing, and that both directions of handover work after stop and EOF. Exercise bounded recovery after decoder exit, a client disconnect and partial group activation. [Sendspin testing guide](https://www.sendspin-audio.com/build/guide/testing/)
4. Record the actual package, FFmpeg and device versions, group size, startup latency, offsets, underruns and any failed scenarios. Repeat using the deployed speaker models before rollout.

The first implementation covers Sendspin receivers on the same reachable LAN and a fixed group. Cast, AirPlay and other receiver protocols require separate integrations. Live membership changes, seek and automatic handback or resume in Music Assistant are outside the first implementation. Treat group size and long-run stability as measured deployment limits.


## Isolated integration result

`tests/sendspin_probe.py` ran against the existing Music Assistant image on the test host in a disposable container with networking disabled. Two encrypted SDK clients connected over container loopback. After one second of silent startup, both received the complete one-second FFmpeg signal as 40 PCM packets with identical server timestamps and payloads (192,000 bytes per client). The probe exercised grouping, paced commits, EOF flushing and cleanup.

The immediate-start probe lost initial PCM on both clients. Treat readiness before the first recitation samples as an implementation requirement. The silent startup demonstrated a viable probe setup, while the minimum reliable delay and the best readiness signal still need validation. The probe measured packet alignment and left physical playback timing and Music Assistant handover for the deployment checks above.
