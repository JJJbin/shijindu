# Source after entering the repository root. Hold fd 9 for the whole shell script.
exec 9<.
python3 -B -c 'from portable.clean_build import build_lock; build_lock(9)'
