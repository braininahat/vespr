# Before making the repo public

- [ ] Every item of docs/GOAL.md holds; the gate's last run is green.
- [ ] The GitHub description is still true word for word (set 2026-12-18): proved end to end, can't crash, can't touch disk or network, sped up by an agent whose every change passed the proofs.
- [ ] Topics (set 2026-12-18, 18 of 20): gpt-2, gpt2, llm, llm-inference, transformer, cpu-inference, formal-verification, formal-methods, verified-software, theorem-proving, proof-carrying-code, rattle, ai-agents, agentic-coding, claude-code, ai-safety, avx2, simd. Add `self-improving-ai` only if the time-lapse is shown as such in the README.
- [ ] Social preview image (1280 × 640), rendered from the time-lapse data: upload by hand under Settings → General → Social preview (the API can't set it).
- [ ] README: the first sentence names GPT-2, Rattle and "formally verified" in plain words (search engines and GitHub search weigh it); the time-lapse GIF is above the fold; benchmark table against llama.cpp and PyTorch; the verdict's axiom list; how to reproduce.
- [ ] A tagged release (v0.1.0) with the binary's verdict attached, so it shows under Releases.
- [ ] Baselines measured again on an idle machine.
- [ ] `gh repo edit braininahat/vespr --visibility public --accept-visibility-change-consequences`
