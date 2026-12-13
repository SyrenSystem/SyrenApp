# Audio regression gate

Run from SyrenApp with SyrenServer alongside it:

```sh
python3 scripts/audio_gate.py
```

The command returns failure if any check fails or a prerequisite is missing. It saves individual logs, command durations, checkout revisions, working tree status, and an overall JSON report under `build/audio-gate/`. It runs sequentially so tests using native audio ports do not compete. The default includes the full Flutter suite and analysis, Python receiver and measurement suites, shell routing fixtures, the full server suite, and the real PipeWire signal check. The server runs through the installed .NET SDK or the .NET 10 SDK container if Podman is available.

For separate checkouts or CI:

```sh
python3 scripts/audio_gate.py --scope app
dbus-run-session -- sh scripts/isolated_audio_gate.sh
```

The second command creates a temporary PipeWire/Pulse session and virtual sink. It does not start WirePlumber, discover sound cards, change the desktop's default sink, connect to the production Snapserver, or contact Spotify. All temporary audio processes belong to this test. On an existing desktop, `python3 scripts/audio_gate.py --scope signal` can also run the private shared graph directly.

Prerequisites are Linux, Python 3, Flutter 3.44.3, libserialport, dpkg tooling, PipeWire and its Pulse server and command line tools, Pulse client tools, and .NET 10 or Podman. CI runs the signal check in Debian trixie with a private D-Bus session. Missing sound tools fail the gate instead of skipping it.

The measurement tests also import NumPy and GStreamer's Python introspection bindings. On Debian or Ubuntu, install `python3-numpy python3-gi gir1.2-gstreamer-1.0` and use `/usr/bin/python3` so those distribution packages are visible. Receiver packaging tests use `pw-config` from `pipewire-bin` to parse the actual packaged Pulse configuration.

The signal container sets `--ulimit rtprio=88:88`, matching the receiver service's `LimitRTPRIO=88`. This lets the private Pulse bridge load its real time module without a desktop RTKit service. The signal test requires that module to remain loaded; a container without either scheduling mechanism fails the check. See [PipeWire's real time module requirements](https://gitlab.freedesktop.org/pipewire/pipewire/-/blob/1.4.2/src/modules/module-rt.c).

## Profile session coverage

Version 3 additionally runs `smoke_sessions.py` with real Snapclient 0.35 Pulse inputs and a real Snapserver. It verifies independent streams, fresh standby audio, simultaneous tones, RTP as another input, confirmed mute and unchanged healthy processes. Control and digital silence limits remain 250 ms. Full local runs require Podman and the built `syren-snapserver-check` image. CI builds the patched Pulse client for AMD64 and ARM64, then uses the AMD64 package and a checksum pinned Snapserver with `SYREN_SIGNAL_NATIVE=1`. The server image gate tests the production server patches.

### Snapclient on the players

The `linux/audio/snapclient` build uses Snapcast 0.35.0 at revision `f1237347`. The `syren2` build gives handshake and clock requests five seconds to complete. A clock reply delayed by two seconds or more triggers a fresh measurement. Audio already in the buffer keeps playing. A network outage longer than the two second audio buffer can still cause silence.

For Spotify, a fresh FLAC header clears the pending samples, resets the decoder and keeps the Pulse output connected. With the matching SyrenServer image, play a short track, wait for the buffer to fill, then skip, pause and resume. Measure both channels at `syren_output_bus`. Check for old audio after the change, a missing start or a full buffer delay. The image build also runs `smoke_sliding.py` with local tracks through the real player and Snapserver. It checks presentation times on the wire. Measure authenticated playback and acoustic latency separately.

From SyrenApp on AMD64 Linux, build the player package and run the full gate with the matching native client:

```sh
podman build --output type=local,dest=build/debian linux/audio/snapclient
podman build --build-arg ARCH=amd64 --output type=local,dest=build/debian linux/audio/snapclient
dpkg-deb -x build/debian/snapclient_0.35.0-1+syren2_amd64.deb build/snapclient-test
PATH="$PWD/build/snapclient-test/usr/bin:$PATH" python3 scripts/audio_gate.py
```

Each build runs `test_timeouts.py` against its packaged binary on loopback, using QEMU for ARM64 on AMD64. The tests delay the handshake and a regular clock reply by 2.5 seconds, check that the same connection survives, and withhold the next reply to check that a dead connection still closes. Use the ARM64 package on the Pis. Keep the original package for rollback.

`smoke_pc_sender.py` runs the production PC capture process against a private PipeWire, Pulse and WirePlumber instance. Hardware discovery is disabled in that instance. It checks advancing silent capture, owner exit, owner heartbeat timeout, killed capture and desktop route restoration. Install WirePlumber 0.5 or later and Pulse utilities, including `parec`, for this check. The existing desktop sink must remain unchanged.

`smoke_ingress.py` sends 1,000 real RTP packets through the production ingress at a 2.5 ms cadence. Kernel receive timestamps must show forwarding delay below 0.5 ms at p95, with no valid packet lost. The forwarding thread must actually run at FIFO 86. The test obtains that limit through a temporary user service when needed. Socket replacement tests also exercise closing and reopening a listener while its forwarding thread waits. These checks protect the small RTP buffer; they do not measure WiFi delivery or physical playback latency.

Receiver buffer tests require at least two 128 frame output cycles and round upward to complete 120 frame packets. A requested 5 ms target therefore uses 360 frames, or 7.5 ms. This avoids recurring local underruns caused by PipeWire rounding the request downward. Physical continuity must still be recorded separately on the actual speaker and network.

The profile tests cover per person priority, pairwise overlap within and between people, three session conflicts, zero desired gain, stale positioning, standby reception, transport selection, coherent generations and ordered revisions. Server tests cover persisted claims, release policy, guest ownership changes and migration. App tests exercise selection ownership, remembered profiles, event routing, default levels and volume coalescing.

Version 3 physical acceptance is tracked in `../SyrenDocs/ProfileSessionsDelivery.md`. The remaining sections describe the version 2 regression contract, which remains in the gate to protect the rollback path.

## Required behavior

The group's ordered source list selects the programme. Low latency changes the laptop transport only. When Spotify is first and playing, enabling low latency must not steal priority. When Spotify pauses or fails and laptop audio remains active, laptop playback should return through RTP if connected, otherwise through Snapcast. A muted group stays silent through all handoffs. When every source is idle and laptop audio is included in the group priority, enabled RTP stays selected between sounds. Pausing and resuming laptop audio must not issue a branch switch or wait for an activity poll in this state.

Normal priority and settings changes must preserve the receiver graph, sender session, and Snapcast connection. They must use current group master volume, speaker level, and laptop source level. Settings arriving during startup must be applied before the first unmute. Repeated unchanged configuration must not issue gain or transport commands. Stop and explicit mute invalidate pending starts and stale gain or unmute commands.

## Automated coverage

| Layer | Checks |
| --- | --- |
| Dart to production Python controls | `test/audio_handoff_contract_test.dart` starts `test/support/audio_receiver.py`, which runs the actual `Session`, `SharedAudioGraph`, software gain readback, and `PacketFilter`. Only device commands and packet delivery are simulated. |
| Priority matrix | Both source orders, single source lists, both activity states, mute and unmute, and one connected session across 32 combinations. The expected winner is computed independently of the application selector. |
| Setting sequences | 200 repeatable transitions with seed 904119 change source activity, order, mute, master, speaker, and source levels. Every step must converge in one refresh without graph teardown. |
| Races | Held gain responses allow mute, Spotify activation, a volume edit, and disable to land during startup or handoff. Assertions check receiver state, the commands sent, and the first audible gain. |
| Lifecycle | Twelve explicit enable/disable cycles require fresh sessions; recovery returns to the current priority winner with confirmed saved gain; moving a speaker between groups applies its new volume. |
| Rapid volume edits | Live slider updates before release, coalesced group and speaker saves, both snapshot/result arrival orders, cancellation on failure or server replacement, stale slider protection, superseded local requests, and one confirmed command for increases and decreases. |
| Existing app tests | Widget controls, delayed status, mute confirmation, stale generations, priority edits and removal, offline activity probes, heartbeat errors, cancellation, source balance, and queueing another coordinator refresh. |
| Receiver and routing | Packet identity, loss, deadlines, muted recovery, invalid control requests, graph link repair after port recreation, sender/guardian death, route restoration, ambiguous ownership, and package upgrades/removal. Package tests discover the built package rather than hard-coding an old version. |
| Server | Both ordered meta stream definitions, 100 activity changes per order, every changed runtime notification, duplicate suppression, 20 settings edits, and no unnecessary stream replacement or client reassignment. Existing event tests cover fragmented source notifications and ignoring volume events. |
| Real signal | `linux/audio/tests/smoke_shared.py` runs real PipeWire, Pulse, RTP sockets, and a virtual hardware sink with synthetic tones. It checks 24 source selections, source isolation, confirmed mute, fresh audio on return, advancing packets, and unchanged process identities. |

The real signal test fails when a branch control command takes 250 ms or more, a captured handoff contains 250 ms or more of continuous digital silence, the selected tone is missing, the other tone leaks, mute is audible, or a process is replaced. These are branch switching regression limits, not measurements of Spotify event delivery or physical acoustic latency. The test uses a simulated Snapclient frontend and cannot validate Spotify authentication or the real Snapclient implementation.

## CI and completion

Both workflows run on pushes, pull requests, merge queues, and manual dispatch, without path filters. App CI retains logs and JSON evidence even on failure. Use these exact required status checks in repository branch protection or rulesets:

- SyrenApp: `Audio regression gate (app)` and `Audio regression gate (signal)`.
- SyrenServer: `Audio regression gate (server)` and `Audio recovery build`.

The workflow files and repository AGENTS.md instructions establish the local and CI completion contract. Server-side branch protection has not been configured by these files; a repository maintainer must require the checks after the workflows are published. A green app-only check does not qualify an untested server revision.

Do not hide a regression with a retry, test exclusion, larger timeout, or mocked selection result. Fix the cause and retain the failing sequence. Re-run the gate after the final code change, and attach its report to the review.

## Physical acceptance still required

Software tests cannot certify audible continuity of the real laptop, network, Snapserver/librespot, Snapclient, and HiFiBerry. Before claiming those paths are fixed, capture the actual output and event timestamps for the following scenarios with the same revisions recorded in the software report:

1. With Spotify above laptop, play both sources, pause Spotify, then resume it. Repeat with laptop first and verify the selected programme and transport after every change.
2. Toggle low latency on and off while laptop audio plays, then while Spotify plays. Repeat at least 20 times. Record output silence and elapsed time from gesture to the correct audible programme. Require return within one second and no gap of 250 ms or more. These are acceptance targets, not results already established.
3. Change group master, speaker level, source balance, mute, source order, group membership, and manual/automatic volume mode while each programme plays. Include combined edits and rapid repeated changes. Unchanged saves must preserve playback.
4. Pause Spotify long enough for Snapclient to recreate its ports, then resume. Check actual sound on both channels, not just the selected-source status.
5. Interrupt RTP and control separately, then restore them. Confirm current priority and saved gain on return. Explicit disable or mute during the interruption must cancel stale playback intent.
6. Exercise an actual Spotify connection failure when reproducible. Recovery means the music resumes on SyrenSystem without reselection or pressing Play. Reauthentication, rediscovery, or a running process alone do not pass. A deliberate pause or device transfer must remain respected. Fault injection can test a recovery mechanism but does not reproduce an unexplained upstream failure.
7. Run the existing calibrated latency and long playback acceptance in `linux/audio/VALIDATION.md`, including a two hour session and CPU pressure.

The current enable/disable implementation tears down shared output and restores the original Snapclient service. Its software lifecycle checks do not prove the physical transition meets the above gap and timing targets. That remains a known validation gap, and may require a transport lifecycle change if measurement fails.

AirPlay casting, from app 3.11.0 with receiver 3.7.0, adds checks with a real iPhone. First run `deploy/snapserver/casting_e2e.py` from SyrenServer against the live stack, with `--target` set to the advertised AirPlay name: without an iPhone, it covers discovery, time to first audio, the catalogue and receivers, the PCM format, the level rule and session end. Then:

1. In Control Center, `SyrenSystem` plays in every room with AirPlay on, and `SyrenSystem · Kantoor` plays only in Kantoor.
2. Pick `SyrenSystem · Kantoor` and `SyrenSystem · Keuken` together, with AirPlay on in both rooms. Both play, in sync with each other.
3. Pick `SyrenSystem` and `SyrenSystem · Kantoor` together from one phone. Kantoor plays the music once.
4. The iPhone volume changes loudness, and the app's room and AirPlay levels still apply on top.
5. Pause for one minute, then resume: playback continues with no new claim. Then pause, start Spotify in the same room and resume AirPlay: AirPlay stays displaced until Spotify stops, because its claim is older.
6. Start Spotify in a room, then AirPlay. The newest claim wins, unless the Rules tab lets Spotify and AirPlay mix.
7. Link the playing iPhone under Me, AirPlay, with no other source of that profile playing there and Follow me off or with a current reading. There is no gap; Follow me and source priority apply from then on.
8. Take over the same name from a Mac. The iPhone's AirPlay stops, the documented exception, the Mac is heard, and the new session belongs to the Mac's owner. Repeat once with the iPhone stopping its AirPlay just before the Mac picks the name.
9. Toggle Private WiFi Address for the home network and restart the phone. The device ID and its link must stay the same. If they do not, record that a phone must be linked again after such a change.
10. Walk out of WiFi range while playing. The room goes quiet or falls back within about 8 seconds, and the session ends within about 60 seconds.
11. While the iPhone plays, run `ss -tn state established '( sport >= :7000 and sport <= :7015 )'` on the PC and note the local address. If it is the PC's WiFi address and playback drops out, turn off WiFi power saving for that connection with `nmcli connection modify "<WiFi name>" 802-11-wireless.powersave 2`.
12. From an iPhone on WiFi, check that the targets stay listed in Control Center for 30 minutes, since several mDNS responders share UDP 5353 on the PC.
13. Play a video and note the audio lag, about 2 seconds expected. This is information only.
14. Set `SYREN_CASTING` to `"0"` and restart the stack. The app shows no AirPlay toggle, hint or Me row within a few seconds. Set it back to `"1"` and restart: the toggles return, and every room keeps its AirPlay setting.

Record the metadata trace of the first iPhone session with `SYREN_CASTING_TRACE=1`, which logs placeholders instead of identity values, and turn it into the `test_recorded_iphone_trace` fixture with synthetic values. AirPlay results belong in `../SyrenDocs/AirPlayCasting-2026-10-08.md`.

## Spotify incident on 2026-09-09

At 16:01:14 CEST, the running librespot 0.8.0 logged `Connection to server closed.` Audio key timeouts followed, then a Connect shutdown and a broken pipe. It reauthenticated around 16:01:19, reported an empty active device, and the Spotify stream later became idle. Snapserver remained running and the speaker stayed connected. No reliable reproduction or cause for the remote connection closing was established.

A proposed process supervisor was removed before deployment because restarting and reauthenticating did not establish that music would resume. Upstream [issue 1419](https://github.com/librespot-org/librespot/issues/1419) describes a similar failure sequence. On the user's subsequent request, [PR 1692](https://github.com/librespot-org/librespot/pull/1692), still unmerged upstream, was applied to current librespot development revision `a1b66d3c8a14e55a9572a9e17467150dca618c9a`. The patch preserves playback state across reconnects. All 26 upstream workspace tests passed. A real recurrence followed by automatic audible playback remains required to verify recovery from the observed incident.

The server's `Audio recovery build` also runs `deploy/snapserver/smoke_snapserver.py` against the native Snapserver binary. It checks 12 source activity transitions and 31 priority stream removals while synthetic PCM continues. This caught Snapserver 0.35.0 dereferencing a deleted iterator in `Stream.RemoveStream`, then calling a deleted meta stream when source activity changed. The image carries a source patch for both. These checks use private ports and do not contact Spotify or the production server. Version and patch checksums are recorded in the server's `deploy/snapserver/versions.json`.

The same build runs `deploy/snapserver/smoke_casting.py` in its `airplay-builder` stage. Two shairport-sync instances, started with the production command and Landlock rules, run against nqptp and a private system bus behind the Avahi relay. The smoke checks AirPlay 2 mode, the configured device IDs and names, both metadata pipes, that nqptp survives stray control names, that the relay denies calls other than Avahi's, that both instances report a lost relay with the `syav` metadata item, that every thread keeps its inherited real time priority, shutdown within 2 seconds, and that an instance refuses to start without nqptp. A build that cannot set FIFO 84 skips only the priority check, and a build that blocks the Landlock calls runs the instances without the Landlock options; the summary says so as `priority_skipped` or `landlock_skipped`. It contacts no sender, host Avahi or broker. Idle instances cannot prove the priority of the player threads, which only exist during a session, so the live priority check after deployment still applies.
