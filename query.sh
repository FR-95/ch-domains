#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
work_dir=$(mktemp -d)
trap 'rm -rf "$work_dir"' EXIT
# Public SWITCH zone-transfer key. Fetch at most once daily; fail before touching snapshots.
dig -y hmac-sha512:tsig-zonedata-ch-public-21-01:stZwEGApYumtXkh73qMLPqfbIDozWKZLkqRvcjKSpRnsor6A6MxixRL6C2HeSVBQNfMW4wer+qjS0ZSfiWiJ3Q== @zonedata.switch.ch +tcp +time=180 +tries=1 +noall +answer +noidnout +onesoa AXFR ch. > "$work_dir/zone.txt"
python3 scripts/capture-zone.py "$work_dir/zone.txt"
