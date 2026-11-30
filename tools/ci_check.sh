#!/usr/bin/env bash
# 本地与 CI 共用的一道门：内容产物、单测、App 编译与 lint。
#
# 用法：
#   tools/ci_check.sh                              # 严格模式：缺依赖就失败
#   PAGELENCE_ALLOW_MISSING=1 tools/ci_check.sh    # 本地临时跳过依赖外部数据的检查
#
# 外部数据（wordfreq、ECDICT CSV、词级来源）不在仓库里，严格模式下缺失会直接
# 失败并列出缺什么——「静默跳过」会让一次全绿的检查实际上什么都没查。
#
# 本脚本要在 macOS 自带的 Bash 3.2 上可跑：变量一律写 ${name}，避免与紧随其后的
# 全角括号被当成变量名的一部分（C.UTF-8 下会报 unbound variable）。
set -euo pipefail
cd "$(dirname "$0")/.."

allow_missing="${PAGELENCE_ALLOW_MISSING:-0}"
required_platform="${PAGELENCE_COMPILE_SDK:-37}"

missing() {
  local what="$1"
  if [[ "${allow_missing}" == "1" ]]; then
    echo "skip: ${what}（PAGELENCE_ALLOW_MISSING=1）" >&2
  else
    echo "error: 缺少 ${what}" >&2
    echo "       安装后重跑，或显式设置 PAGELENCE_ALLOW_MISSING=1 跳过。" >&2
    exit 1
  fi
}

# 门禁开头先把 SDK 说清楚：CI 依赖 runner 预装的 API 37，本机则读 local.properties。
sdk_root="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
if [[ -z "${sdk_root}" && -f local.properties ]]; then
  sdk_root="$(sed -n 's/^sdk\.dir=//p' local.properties | head -1)"
fi
if [[ -z "${sdk_root}" || ! -d "${sdk_root}" ]]; then
  echo "error: 找不到 Android SDK（ANDROID_HOME / ANDROID_SDK_ROOT / local.properties 的 sdk.dir 都不可用）" >&2
  exit 1
fi
# 平台目录可能是 android-37 或 android-37.0（预览版命名），两者都接受。
platform_dir="$(ls -d "${sdk_root}"/platforms/android-"${required_platform}"* 2>/dev/null | head -1)"
if [[ -z "${platform_dir}" ]]; then
  echo "error: 缺少 SDK Platform ${required_platform}（${sdk_root}/platforms/android-${required_platform}*）" >&2
  echo "       用 sdkmanager 安装 platforms;android-${required_platform} 后重跑。" >&2
  exit 1
fi
if [[ ! -d "${sdk_root}/build-tools" ]] || [[ -z "$(ls -A "${sdk_root}/build-tools" 2>/dev/null)" ]]; then
  echo "error: 缺少 Android Build-Tools（${sdk_root}/build-tools 为空）" >&2
  exit 1
fi
echo "android sdk: ${sdk_root}（$(basename "${platform_dir}")，build-tools $(ls "${sdk_root}/build-tools" | tail -1)）" >&2
if [[ "${allow_missing}" == "1" ]]; then
  echo "note: 外部数据缺失时只跳过 wordfreq / 词级来源 / ECDICT 三项，内容与单测仍会执行" >&2
fi

python3 tools/check_strings.py
python3 tools/migrate/import_reference_data.py --check
python3 tools/build_alice_book.py --check
python3 tools/build_dolittle_book.py --check
python3 tools/build_shelf.py --check
python3 tools/build_assessment_bank.py --check
python3 tools/build_full_dictionary.py --check
python3 tools/build_lexicon.py --check

if ! python3 -c "import wordfreq" 2>/dev/null; then
  missing "wordfreq 3.0.2（pip install wordfreq==3.0.2）"
elif [[ -z "${PAGELENCE_WEB_WORD_LEVELS:-}" || -z "${PAGELENCE_CEFR_WORDNET_TSV:-}" ]]; then
  missing "词级来源 PAGELENCE_WEB_WORD_LEVELS 与 PAGELENCE_CEFR_WORDNET_TSV"
  python3 tools/build_word_frequencies.py --check
else
  python3 tools/build_word_levels.py --check
  python3 tools/build_word_frequencies.py --check
fi

if [[ -n "${ECDICT_CSV:-}" ]]; then
  python3 tools/build_dictionaries.py --ecdict-csv "$ECDICT_CSV" --check
else
  missing "ECDICT_CSV（完整 ECDICT CSV 路径）"
fi

python3 tools/validate/validate_content.py
python3 -m unittest discover -s tools/bookgen/tests
python3 tools/bookgen builtin --check

# :presentation 必须保持 Android-free，M5 才能直接复用。
if grep -rqE "^import (android|androidx)\." presentation/src/main/kotlin; then
  echo "error: :presentation 引入了 Android 依赖" >&2
  grep -rnE "^import (android|androidx)\." presentation/src/main/kotlin >&2
  exit 1
fi

# :ui-eink 是自建设计系统：不能引入 material3 或图标库（见 docs/app-eink.md）。
if grep -rqE "^import androidx\.compose\.material" ui-eink/src/main/kotlin; then
  echo "error: :ui-eink 引入了 Material 组件，墨水屏壳应使用自建组件" >&2
  grep -rnE "^import androidx\.compose\.material" ui-eink/src/main/kotlin >&2
  exit 1
fi

# App 与 UI 必须真的编译：只跑 :core/:data 单测时，界面层的编译错误会漏过去。
# 两个壳都要编译，否则「一套核心两个壳」会退化成只编译普通版。
./gradlew :core:test :data:test :sync:test :presentation:test --console=plain
./gradlew :app-phone:assembleDebug :app-eink:assembleDebug --console=plain
./gradlew :app-phone:lintDebug :app-eink:lintDebug :ui-eink:lintDebug --console=plain
