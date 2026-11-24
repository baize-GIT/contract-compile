# Third-party components

- Steam Audio Unity plugin 4.8.1: https://github.com/ValveSoftware/steam-audio . The included `third_party/SteamAudio.unitypackage` is the unmodified official release. Steam Audio is Apache-2.0 licensed; bundled third-party notices are in `third_party/SteamAudio-THIRDPARTY.md`. Consult the upstream release and license before redistribution or commercial deployment.
- MMAudio source is downloaded separately at commit `974010a026c731054592d8f777218bd9d85a6c24`: https://github.com/hkchengrex/MMAudio . Code is MIT licensed. Model checkpoints are CC-BY-NC-4.0 and are NOT included in this archive.
- CLIP and BigVGAN checkpoints are downloaded separately on the tester's machine. Their upstream model cards and licenses apply.
- The small fixture WAV files are synthetic test signals, not generated model outputs. `tester/transmission_mlp.json` is the small synthetic-teacher transmission model from this reproduction, not the MMAudio generator.
- No city scene or third-party scene assets are included.
