# Shared settings for every benchmark, so that Vespr and the baselines run alike.
# This machine: i9-14900KF with one performance core offline; the seven online performance cores
# are CPUs 0 2 4 6 10 12 14 (their hyperthread siblings and the efficiency cores are left idle).
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
WEIGHTS=$ROOT/weights/gpt2
P_CORES=0,2,4,6,10,12,14
THREAD_COUNTS="1 7"
GEN_TOKENS=128
# The prompt: reference/prompts.json entry 1, 11 tokens.
PROMPT_INDEX=1
cores_for() { echo "$P_CORES" | cut -d, -f1-"$1"; }
