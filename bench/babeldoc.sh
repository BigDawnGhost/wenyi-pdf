#!/bin/sh
# babeldoc.sh DOCUMENT: let plain BabelDOC, as it is on PyPI, parse the measured pages.
#
# It runs as a program of its own, from its own environment, and only its files are read:
#   uv venv work/bench/babeldoc/venv
#   uv pip install --python work/bench/babeldoc/venv/bin/python babeldoc==0.8.2
# No translation is asked for. The address below leads nowhere on purpose.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
python=${PYTHON:-python}
base=$here/../work/bench/babeldoc
name=$1
pages=$(cd "$here" && "$python" -c "import sys; from documents import pages_of; \
print(','.join(str(page + 1) for page in pages_of(sys.argv[1])))" "$name")
mkdir -p "$base/run/$name"
"$base/venv/bin/babeldoc" --files "$here/../work/bench/pdf/$name.pdf" --pages "$pages" \
    --output "$base/run/$name" --working-dir "$base/run/$name/work" --debug --skip-translation \
    --openai --openai-model none --openai-base-url http://127.0.0.1:9 --openai-api-key none \
    --lang-in en --lang-out zh >"$base/run/$name/log.txt" 2>&1
"$python" "$here/babeldoc.py" "$base/run/$name/work" "$base/$name.json"
rm -r "$base/run/$name"
