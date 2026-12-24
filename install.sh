#!/usr/bin/env bash
# Installs the Rust agent harness into an agent's skills directory: the
# rust-development skill plus the third-party companion skills it cross-links
# (see "Third-party skills" in README.md). Idempotent: re-running adds what is
# missing and re-points the symlinks; existing clones are kept unless --update.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILLS_DIR="$HOME/.zcode/skills"
THIRD_PARTY_DIR="$HOME/agent-skills"
UPDATE=false

usage() {
    cat <<'EOF'
Usage: install.sh [--skills-dir DIR] [--third-party-dir DIR] [--update]
  --skills-dir       the agent's skills directory (default: ~/.zcode/skills;
                     e.g. ~/.claude/skills for Claude Code; run once per hub)
  --third-party-dir  where third-party repositories are cloned, shared between
                     hubs (default: ~/agent-skills)
  --update           fast-forward existing third-party clones first
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --skills-dir|--third-party-dir)
            if [[ $# -lt 2 ]]; then
                echo "install.sh: $1 needs a value" >&2
                exit 2
            fi
            if [[ "$1" == --skills-dir ]]; then
                SKILLS_DIR="$2"
            else
                THIRD_PARTY_DIR="$2"
            fi
            shift 2
            ;;
        --update)
            UPDATE=true
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "install.sh: unknown argument: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

mkdir -p "$SKILLS_DIR" "$THIRD_PARTY_DIR"
SKILLS_DIR="$(cd "$SKILLS_DIR" && pwd)"
THIRD_PARTY_DIR="$(cd "$THIRD_PARTY_DIR" && pwd)"

# Third-party clones: <dir>|<repository>.
REPOS=(
    "rust-skills|https://github.com/leonardomso/rust-skills"
    "postgres-skills|https://github.com/microsoft/postgres-skills"
    "BeautifulRust|https://github.com/morganlinton/BeautifulRust"
)
# Skills linked into SKILLS_DIR: <clone dir>|<skill dir inside the clone, empty
# for the clone root>|<skill name>.
# Only rust-review and rust-port come from BeautifulRust: its rust-best-practices
# skill triggers on every Rust task and overlaps rust-skills (see README.md).
SKILLS=(
    "rust-skills||rust-skills"
    "postgres-skills|plugin/skills/postgresql-best-practices|postgresql-best-practices"
    "BeautifulRust|skills/rust-review|rust-review"
    "BeautifulRust|skills/rust-port|rust-port"
)

# sync_clone <dir> <repository>: shallow clone, or fast-forward on --update
sync_clone() {
    if [[ -d "$1/.git" ]]; then
        if [[ "$UPDATE" == true ]]; then
            git -C "$1" pull --ff-only --quiet
            echo "updated $1"
        fi
        return
    fi
    if [[ -e "$1" ]]; then
        echo "install.sh: $1 exists and is not a git clone; move it away and re-run" >&2
        exit 1
    fi
    git clone --depth 1 --quiet "$2" "$1"
    echo "cloned  $1"
}

# link <target> <skill name>: idempotent symlink in SKILLS_DIR; never touches
# anything that is not a symlink
link() {
    local link_path="$SKILLS_DIR/$2"
    if [[ -L "$link_path" ]]; then
        if [[ "$(readlink "$link_path")" == "$1" ]]; then
            return
        fi
        rm "$link_path"
    elif [[ -e "$link_path" ]]; then
        echo "install.sh: $link_path exists and is not a symlink; move it away and re-run" >&2
        exit 1
    fi
    ln -s "$1" "$link_path"
    echo "linked  $2 -> $1"
}

for entry in "${REPOS[@]}"; do
    IFS='|' read -r dir repo <<< "$entry"
    sync_clone "$THIRD_PARTY_DIR/$dir" "$repo"
done
for entry in "${SKILLS[@]}"; do
    IFS='|' read -r dir skill_dir name <<< "$entry"
    target="$THIRD_PARTY_DIR/$dir"
    if [[ -n "$skill_dir" ]]; then
        target="$target/$skill_dir"
    fi
    link "$target" "$name"
done
link "$REPO_ROOT/skills/rust-development" rust-development

# Every entry must resolve to a skill.
names=(rust-development)
for entry in "${SKILLS[@]}"; do
    IFS='|' read -r _ _ name <<< "$entry"
    names+=("$name")
    if [[ ! -f "$SKILLS_DIR/$name/SKILL.md" ]]; then
        echo "install.sh: $SKILLS_DIR/$name has no SKILL.md" >&2
        exit 1
    fi
done
echo "Installed in $SKILLS_DIR: ${names[*]}"
