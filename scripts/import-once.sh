#!/usr/bin/env bash
set +x
set -euo pipefail

usage() {
    printf '%s\n' 'Usage: bash import-once.sh --archive OWNER/REPO [--spoj-handle USER] [--vnoj-handle USER] [--dmoj-handle USER]' \
        'Options: --directory PATH, --branch BASE, --author-name NAME, --author-email EMAIL, --ref REF, --headless, --no-push' \
        'Browser: --browser chromium|chrome|chrome-beta|msedge|msedge-beta, or --cdp-url http://127.0.0.1:9222'
}

die() { printf '%s\n' "$*" >&2; exit 1; }
step() { printf '\n==> %s\n' "$*"; }
confirm() {
    local answer
    read -r -p "$1 [y/N] " answer && [[ $answer =~ ^([yY]|[yY][eE][sS])$ ]]
}
yaml_string() {
    local value=$1
    printf "'%s'" "${value//\'/\'\'}"
}

archive= directory= branch=main author_name= author_email= ref=v1
spoj_handle= vnoj_handle= dmoj_handle= headless=false no_push=false browser= cdp_url=
while (($#)); do
    case $1 in
        -h|--help) usage; exit 0 ;;
        --headless) headless=true; shift ;;
        --no-push) no_push=true; shift ;;
        --archive|--directory|--branch|--author-name|--author-email|--ref|--spoj-handle|--vnoj-handle|--dmoj-handle|--browser|--cdp-url)
            (($# >= 2)) && [[ -n $2 && $2 != --* ]] || die "Missing value for $1."
            option=${1#--}
            printf -v "${option//-/_}" '%s' "$2"
            shift 2 ;;
        *) usage >&2; die "Unknown option: $1" ;;
    esac
done
[[ $archive =~ ^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$ ]] || die "--archive must look like owner/repository."
[[ -n $spoj_handle || -n $vnoj_handle || -n $dmoj_handle ]] || die "Pass at least one judge handle."
case $browser in
    ''|chromium|chrome|chrome-beta|msedge|msedge-beta) ;;
    *) die "Choose chromium, chrome, chrome-beta, msedge, or msedge-beta for --browser." ;;
esac
[[ -z $cdp_url || -z $browser ]] || die "Pass either --browser or --cdp-url, not both."
[[ -z $cdp_url || $cdp_url =~ ^(http|ws)://(127\.0\.0\.1|localhost|\[::1\]):[0-9]+(/.*)?$ ]] ||
    die "--cdp-url must be a local address such as http://127.0.0.1:9222."
git check-ref-format --branch "$branch" >/dev/null
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "Install Python 3.11 or later."

umask 077
tool=${XDG_DATA_HOME:-"$HOME/.local/share"}/cp-sync
python=$tool/venv/bin/python
package=cp-sync
dmoj_login=
if [[ -n $dmoj_handle && ( -n $browser || -n $cdp_url ) ]]; then dmoj_login=https://dmoj.ca/accounts/login/; fi
if [[ -n $spoj_handle || -n $vnoj_handle || -n $dmoj_login ]]; then package='cp-sync[browser]'; fi
step "Installing $package ($ref) into $tool"
[[ -x $python ]] || python3 -m venv "$tool/venv"
"$python" -m pip install --quiet --upgrade "$package @ git+https://github.com/ThanhNguyxnOrg/cp-sync@$ref"
"$python" -m pip install --quiet --force-reinstall --no-deps "cp-sync @ git+https://github.com/ThanhNguyxnOrg/cp-sync@$ref"
channel=
if [[ $package != cp-sync && -z $cdp_url ]]; then
    if [[ -z $browser && -t 0 ]]; then
        installed=$("$python" -m cp_sync.browser --list-channels)
        if [[ -n $installed ]]; then
            choices=(chromium)
            while IFS= read -r choice; do choices+=("$choice"); done <<< "$installed"
            printf '%s\n' 'Choose a browser for the dedicated cp-sync profile:'
            for i in "${!choices[@]}"; do printf '  %s. %s\n' "$((i+1))" "${choices[i]}"; done
            read -r -p 'Browser [1]: ' choice
            choice=${choice:-1}
            [[ $choice =~ ^[1-5]$ && $choice -le ${#choices[@]} ]] || die "Choose a browser number from the list."
            browser=${choices[choice-1]}
        fi
    fi
    if [[ -n $browser && $browser != chromium ]]; then
        channel=$browser
    else
        "$python" -m playwright install chromium
    fi
fi

directory=${directory:-"$HOME/${archive##*/}"}
step "Preparing $archive in $directory"
[[ -e $directory/.git ]] || git clone "https://github.com/$archive.git" "$directory"
cd -- "$directory"
directory=$PWD
origin=$(git remote get-url origin)
case $origin in
    */"$archive"|*/"$archive.git"|*:"$archive"|*:"$archive.git") ;;
    *) die "$directory exists but its origin is not $archive. Pass --directory with another path." ;;
esac
[[ -z $(git status --porcelain) ]] || die "$directory has uncommitted changes. Commit or stash them first."
git fetch origin "$branch"
import_branch="cp-sync/import-$(date +%Y%m%d-%H%M%S)"
[[ $import_branch != "$branch" ]] || die "The import branch must differ from the base branch."
author_name=${author_name:-$(git config user.name || true)}
author_email=${author_email:-$(git config user.email || true)}
[[ -n $author_name && -n $author_email ]] || die "Configure Git author identity or pass --author-name and --author-email."
git switch --create "$import_branch" "origin/$branch"

dmoj_token=${DMOJ_TOKEN:-}
if [[ -n $dmoj_handle && -z $dmoj_token ]]; then
    read -rs -p 'DMOJ API token (Edit Profile; omit the Bearer prefix): ' dmoj_token || die "Could not read the DMOJ token."
    printf '\n'
    [[ -n $dmoj_token ]] || die "DMOJ requires an API token from https://dmoj.ca/edit/profile/."
fi

sync_judge() (
    local name=$1
    shift
    export CP_SYNC_DEBUG_DIR="$tool/debug"
    export CP_SYNC_INTERACTIVE=1
    if [[ $name == dmoj ]]; then export DMOJ_TOKEN=$dmoj_token; fi
    "$python" -m cp_sync --config "$tool/import-$name.yml" --workspace "$directory" "$@"
)

ready=()
for name in spoj vnoj dmoj; do
    profile=
    case $name in
        spoj) handle=$spoj_handle; login=https://www.spoj.com/login/ ;;
        vnoj) handle=$vnoj_handle; login=https://oj.vnoi.info/accounts/login/ ;;
        dmoj) handle=$dmoj_handle; login=$dmoj_login ;;
    esac
    [[ -n $handle ]] || continue
    if [[ -n $login && -n $cdp_url ]]; then
        step "Sign in to $name as $handle in your own browser"
        printf 'Open %s in the browser listening on %s and sign in, then press Enter here.\n' "$login" "$cdp_url"
        read -r _
    elif [[ -n $login ]]; then
        profile=$tool/profiles/$name
        step "Sign in to $name as $handle in the browser, then return here and press Enter"
        if [[ -n $channel ]]; then
            profile+="-$channel"
            "$python" -m cp_sync.browser "$profile" "$login" --channel "$channel"
        else
            "$python" -m cp_sync.browser "$profile" "$login"
        fi
    fi
    {
        printf 'author_name: %s\nauthor_email: %s\nfail_on_judge_error: true\n' "$(yaml_string "$author_name")" "$(yaml_string "$author_email")"
        if [[ $name == dmoj ]]; then printf 'statement_image_limit: 0\n'; fi
        printf 'judges:\n  %s:\n    handle: %s\n    mode: best\n' "$name" "$(yaml_string "$handle")"
        if [[ -n $login && -n $cdp_url ]]; then printf '    browser_cdp_url: %s\n' "$(yaml_string "$cdp_url")"; fi
        if [[ -n $profile ]]; then
            printf '    browser_profile: %s\n    browser_headless: %s\n' "$(yaml_string "$profile")" "$headless"
            if [[ -n $channel ]]; then printf '    browser_channel: %s\n' "$(yaml_string "$channel")"; fi
        fi
    } > "$tool/import-$name.yml"
    step "Previewing $name (nothing is written yet)"
    status=0
    output=$(sync_judge "$name" --dry-run) || status=$?
    printf '%s\n' "$output"
    blocked=false
    found=false
    while IFS= read -r line; do
        case $line in
            "WARNING: $name: "*"Cloudflare challenge"*|"WARNING: $name: "*"HTTP 403"*) blocked=true ;;
            "Would archive platforms/$name/"*) found=true ;;
        esac
    done <<< "$output"
    if ((status == 0)) && [[ $blocked == false && $found == true ]]; then
        ready+=("$name")
    else
        printf 'Skipping %s: preview did not verify new accessible submissions.\n' "$name" >&2
    fi
done

[[ -n ${ready[0]-} ]] || { printf 'Nothing new to archive.\n'; exit 0; }
confirm "Archive these submissions now?" || { printf 'Stopped. No submissions were archived.\n'; exit 0; }
before=$(git rev-parse HEAD)
for name in "${ready[@]}"; do sync_judge "$name"; done
unset dmoj_token
count=$(git rev-list --count "$before..HEAD")
((count)) || { printf 'Nothing new to push.\n'; exit 0; }
git log --format='%h %ad %s' --date=iso "$before..HEAD"
base_url=$(python3 -c 'import sys; from urllib.parse import quote; print(quote(sys.argv[1], safe=""))' "$branch")
compare_url="https://github.com/$archive/compare/$base_url...${import_branch}?expand=1"
if [[ $no_push == true ]] || ! confirm "Push $count commit(s) to $import_branch and open a pull request into $branch?"; then
    printf '\nNot pushed. Review %s in %s. When ready, run:\ngit push -u origin %s\nThen open a pull request: %s\n' \
        "$import_branch" "$directory" "$import_branch" "$compare_url"
    exit 0
fi

git fetch origin "$branch"
git rebase --committer-date-is-author-date "origin/$branch"
git push -u origin "HEAD:refs/heads/$import_branch"
title='Import SPOJ/VNOJ submissions'
if [[ -n $dmoj_handle ]]; then title='Import competitive programming submissions'; fi
if command -v gh >/dev/null && gh auth status --hostname github.com >/dev/null 2>&1 &&
    gh pr create --repo "$archive" --base "$branch" --head "$import_branch" --title "$title" \
        --body 'One-time cp-sync import. Review the archived solutions, statements, and submission timestamps before merging.'; then
    exit 0
fi
printf 'Open a pull request: %s\n' "$compare_url"
