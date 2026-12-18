#!/usr/bin/env bash
# Measures llama.cpp (f32 GGUF, CPU only) and PyTorch (HF transformers, f32, CPU) on GPT-2 small,
# with the prompt, token count and thread counts of common.sh. Writes bench/baselines.json.
# Needs: ~/repos/llama.cpp built, weights/gpt2/gpt2-f32.gguf (see README), and .venv.
set -euo pipefail
source "$(dirname "$0")/common.sh"
LLAMA=${LLAMA:-$HOME/repos/llama.cpp}
prompt_tokens=$("$ROOT/.venv/bin/python" -c "import json;print(len(json.load(open('$ROOT/reference/expected.json'))[$PROMPT_INDEX]['prompt_ids']))")
out=$ROOT/bench/baselines.json
echo '{"machine": "'"$(lscpu | sed -n 's/^Model name: *//p')"'", "runs": [' > "$out.tmp"
first=1
for t in $THREAD_COUNTS; do
  cores=$(cores_for "$t")
  # llama.cpp: prompt processing and generation measured separately, 5 repetitions each.
  json=$(taskset -c "$cores" "$LLAMA/build/bin/llama-bench" -m "$WEIGHTS/gpt2-f32.gguf" \
      -p "$prompt_tokens" -n "$GEN_TOKENS" -t "$t" -ngl 0 -r 5 -o json 2>/dev/null)
  for kind in prompt gen; do
    rate=$(echo "$json" | "$ROOT/.venv/bin/python" -c "
import json,sys
rows=json.load(sys.stdin)
r=[x for x in rows if (x['n_prompt']>0) == ('$kind'=='prompt')][0]
print(r['avg_ts'])")
    [ $first = 1 ] || echo ',' >> "$out.tmp"; first=0
    echo "{\"system\": \"llama.cpp f32\", \"threads\": $t, \"phase\": \"$kind\", \"tokens_per_second\": $rate}" >> "$out.tmp"
  done
  # PyTorch: greedy generation with HF transformers.
  rate=$(OMP_NUM_THREADS=$t taskset -c "$cores" "$ROOT/.venv/bin/python" "$ROOT/bench/torch_baseline.py" "$t")
  echo ",{\"system\": \"PyTorch f32 (HF transformers)\", \"threads\": $t, \"phase\": \"gen\", \"tokens_per_second\": $rate}" >> "$out.tmp"
done
echo ']}' >> "$out.tmp"
mv "$out.tmp" "$out"
cat "$out"
