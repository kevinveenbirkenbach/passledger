#!/usr/bin/env bash
set -euo pipefail

mapfile -t non_ubuntu_sources < <(grep -L -E 'ubuntu\.com|apt-mirrors\.txt' /etc/apt/sources.list.d/* 2>/dev/null)
if ((${#non_ubuntu_sources[@]})); then
	sudo rm -f -- "${non_ubuntu_sources[@]}"
fi

sudo apt-get update
sudo apt-get install --yes --no-install-recommends python3-pytest
