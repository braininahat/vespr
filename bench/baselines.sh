#!/usr/bin/env bash
# Measures Vespr and the baselines on GPT-2 small, with the prompt, token count and cores of
# common.sh, and writes bench/baselines.json:
#   llama.cpp f32, CPU only: llama-bench, plain greedy (prompt and generation separately);
#   llama.cpp f32 with prompt-lookup decoding (llama-lookup), since Vespr also guesses tokens;
#   PyTorch f32 (HF transformers), greedy with a KV cache;
#   Vespr (bench/run.py) on the benchmark prompt, and on each of the 12 reference prompts.
# Needs: a CPU-only llama.cpp build with examples (see README), weights/gpt2/gpt2-f32.gguf, .venv.
#   bench/baselines.sh VESPR_BINARY
set -euo pipefail
source "$(dirname "$0")/common.sh"
VESPR=$(realpath "$1")
LLAMA_BIN=${LLAMA_BIN:-$HOME/repos/llama.cpp/build-cpu/bin}
PY=$ROOT/.venv/bin/python
prompt=$("$PY" -c "import json;print(json.load(open('$ROOT/reference/expected.json'))[$PROMPT_INDEX]['prompt'], end='')")
prompt_tokens=$("$PY" -c "import json;print(len(json.load(open('$ROOT/reference/expected.json'))[$PROMPT_INDEX]['prompt_ids']))")
out=$ROOT/bench/baselines.json
rows=()
row() { rows+=("$1"); echo "$1" >&2; }
for t in $THREAD_COUNTS; do
  cores=$(cores_for "$t")
  cmd="taskset -c $cores $LLAMA_BIN/llama-bench -m weights/gpt2/gpt2-f32.gguf -p $prompt_tokens -n $GEN_TOKENS -t $t -ngl 0 -r 5 -o json"
  json=$(cd "$ROOT" && $cmd 2>/dev/null)
  for kind in prompt gen; do
    rate=$(echo "$json" | "$PY" -c "
import json,sys
r=[x for x in json.load(sys.stdin) if (x['n_prompt']>0) == ('$kind'=='prompt')][0]
print(round(r['avg_ts'],2))")
    row "{\"system\": \"llama.cpp f32\", \"threads\": $t, \"phase\": \"$kind\", \"tokens_per_second\": $rate, \"command\": \"$cmd\"}"
  done
  cmd="OMP_NUM_THREADS=$t taskset -c $cores .venv/bin/python bench/torch_baseline.py $t"
  rate=$(cd "$ROOT" && OMP_NUM_THREADS=$t taskset -c "$cores" "$PY" bench/torch_baseline.py "$t")
  row "{\"system\": \"PyTorch f32 (HF transformers)\", \"threads\": $t, \"phase\": \"gen\", \"tokens_per_second\": $rate, \"command\": \"$cmd\"}"
  # llama.cpp prompt lookup: the median of 5 runs of its own "decoded N tokens ... speed" line.
  for draft in 1 3 8 16 32 64; do
    cmd="taskset -c $cores $LLAMA_BIN/llama-lookup -m weights/gpt2/gpt2-f32.gguf -p <prompt> -n $GEN_TOKENS -t $t --temp 0 -ngl 0 --spec-draft-n-max $draft"
    rate=$(for i in 1 2 3 4 5; do (cd "$ROOT" && taskset -c "$cores" "$LLAMA_BIN/llama-lookup" -m weights/gpt2/gpt2-f32.gguf \
        -p "$prompt" -n "$GEN_TOKENS" -t "$t" --temp 0 -ngl 0 --spec-draft-n-max "$draft" 2>&1) \
        | sed -n 's/.*decoded .* speed: *\([0-9.]*\) t\/s.*/\1/p'; done | sort -n | sed -n 3p)
    row "{\"system\": \"llama.cpp f32, prompt lookup (draft $draft)\", \"threads\": $t, \"phase\": \"gen\", \"tokens_per_second\": $rate, \"command\": \"$cmd\"}"
  done
  # Vespr runs seven threads; on fewer cores they share them.
  rate=$(cd "$ROOT" && "$PY" bench/run.py "$VESPR" "$t" | "$PY" -c "import json,sys;print(json.load(sys.stdin)['tokens_per_second'])")
  row "{\"system\": \"Vespr\", \"threads\": $t, \"phase\": \"gen\", \"prompt\": $PROMPT_INDEX, \"tokens_per_second\": $rate, \"command\": \"bench/run.py <binary> $t\"}"
done
# Vespr on every reference prompt, seven cores: its guess helps some prompts more than others.
for k in $(seq 0 11); do
  rate=$(cd "$ROOT" && BENCH_PROMPT=$k BENCH_RUNS=3 "$PY" bench/run.py "$VESPR" 7 | "$PY" -c "import json,sys;print(json.load(sys.stdin)['tokens_per_second'])")
  row "{\"system\": \"Vespr\", \"threads\": 7, \"phase\": \"gen\", \"prompt\": $k, \"tokens_per_second\": $rate, \"command\": \"BENCH_PROMPT=$k BENCH_RUNS=3 bench/run.py <binary> 7\"}"
done
# llama.cpp prompt lookup at its longest draft, on every reference prompt, seven cores (median of 3).
for k in $(seq 0 11); do
  prompt_k=$("$PY" -c "import json;print(json.load(open('$ROOT/reference/prompts.json'))[$k])")
  rate=$(for i in 1 2 3; do (cd "$ROOT" && taskset -c "$P_CORES" "$LLAMA_BIN/llama-lookup" -m weights/gpt2/gpt2-f32.gguf \
      -p "$prompt_k" -n "$GEN_TOKENS" -t 7 --temp 0 -ngl 0 --spec-draft-n-max 64 2>&1) \
      | sed -n 's/.*decoded .* speed: *\([0-9.]*\) t\/s.*/\1/p'; done | sort -n | sed -n 2p)
  row "{\"system\": \"llama.cpp f32, prompt lookup (draft 64)\", \"threads\": 7, \"phase\": \"gen\", \"prompt\": $k, \"tokens_per_second\": $rate, \"command\": \"llama-lookup -m weights/gpt2/gpt2-f32.gguf -p <prompt $k> -n $GEN_TOKENS -t 7 --temp 0 -ngl 0 --spec-draft-n-max 64\"}"
done
{
  echo "{\"machine\": \"$(lscpu | sed -n 's/^Model name: *//p')\", \"cores\": \"$P_CORES\", \"tokens\": $GEN_TOKENS,"
  echo " \"vespr_commit\": \"$(git -C "$ROOT" rev-parse HEAD)\", \"llama_cpp_commit\": \"$(git -C "$LLAMA_BIN/../.." rev-parse --short HEAD)\","
  echo " \"runs\": ["
  printf '%s\n' "${rows[@]}" | sed '$!s/$/,/'
  echo "]}"
} > "$out.tmp"
"$PY" -m json.tool "$out.tmp" > "$out" && rm "$out.tmp"
echo "wrote $out" >&2
