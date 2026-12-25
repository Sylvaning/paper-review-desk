#!/bin/sh
# 启动论文审稿台并打开浏览器。Linux 直接运行本文件，macOS 双击 start-mac.command。
cd "$(dirname "$0")" || exit 1
for python in python3 python3.14 python3.13 python3.12 python3.11 python3.10 \
  /usr/local/bin/python3 /opt/homebrew/bin/python3 python; do
  if "$python" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
    exec "$python" -m paper_review_desk "$@"
  fi
done
echo "需要 Python 3.10 或更新的版本。请从 https://www.python.org/downloads/ 下载安装，然后重新运行。"
[ "$(uname)" = Darwin ] && open https://www.python.org/downloads/
printf "按回车键关闭 "
read -r _
exit 1
