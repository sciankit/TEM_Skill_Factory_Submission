#!/bin/zsh
# One-time setup, on a Mac with the Microscopy Hackathon 3 desktop app installed (it provides the EDMORE runtime:
# the Talos twin, emtwin and a Python with the AutoScript client).
#   factory/setup.sh                 clones the organisers' bench (MLM3_Challenges) from GitHub
#   MLM3=/path/to/MLM3_Challenges factory/setup.sh      uses a copy you already have
cd "$(dirname "$0")" || exit 1
RT=$(ls -d "$HOME/Library/Application Support/Microscopy Hackathon 3/runtime/"*/ 2>/dev/null | head -1)
[ -n "$RT" ] || { echo "EDMORE runtime not found: install and start the Microscopy Hackathon 3 app once"; exit 1; }
mkdir -p third_party/edmore_shim/vendor
ln -sfn "${RT}emtwin" third_party/edmore_shim/vendor/emtwin
ln -sfn "${RT}twin" third_party/edmore_shim/vendor/talos-twin
ln -sfn "${RT}sem" third_party/edmore_shim/vendor/sem-twin
if [ -n "$MLM3" ]; then ln -sfn "$MLM3" third_party/MLM3_Challenges
elif [ ! -e third_party/MLM3_Challenges ]; then git clone --depth 1 https://github.com/christophys/MLM3_Challenges.git third_party/MLM3_Challenges
fi
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; }
echo "ready: .venv/bin/python run.py lint"
