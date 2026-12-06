<#
.SYNOPSIS
  One-time import of your SPOJ, VNOJ, and/or DMOJ submissions into a GitHub archive, from your own Windows machine.

.DESCRIPTION
  Installs cp-sync, clones (or updates) your archive repository, previews the import, then archives the
  best accepted solution per problem with a README statement as commits dated at submission time.
  After confirmation, it pushes an import branch and opens a pull request or prints a link to open one.
  Nothing is scheduled; run it again later to pick up new submissions.

  SPOJ and VNOJ sign-ins stay in dedicated browser profiles under %LOCALAPPDATA%\cp-sync\profiles.
  With -CdpUrl, cp-sync instead attaches to a Chrome or Edge you started yourself with
  --remote-debugging-port on a separate --user-data-dir, and uses the sign-in in that window.
  DMOJ uses DMOJ_TOKEN or a masked token prompt. It also uses the browser if -Browser
  or -CdpUrl is passed explicitly. The script does not save the token.
  cp-sync does not solve or bypass access challenges.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File import-once.ps1 -Archive you/competitive-programming -SpojHandle you -VnojHandle you -DmojHandle you
#>
param(
    [Parameter(Mandatory = $true)][string]$Archive,
    [string]$SpojHandle = "",
    [string]$VnojHandle = "",
    [string]$Directory = (Join-Path $HOME (Split-Path $Archive -Leaf)),
    [string]$Branch = "main",
    [string]$AuthorName = "",
    [string]$AuthorEmail = "",
    [string]$Ref = "v1",
    [switch]$Headless,
    [switch]$NoPush,
    [string]$DmojHandle = "",
    [ValidateSet("chromium", "chrome", "chrome-beta", "msedge", "msedge-beta")][string]$Browser,
    [string]$CdpUrl = ""
)
$ErrorActionPreference = "Stop"

function Step([string]$Text) { Write-Host "`n==> $Text" -ForegroundColor Cyan }
function Check([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)." }
}
function Confirm([string]$Question) {
    (Read-Host "$Question [y/N]").Trim().ToLower() -in @("y", "yes")
}

function Get-ImportCompareUrl([string]$Archive, [string]$Branch, [string]$ImportBranch) {
    $Base = [uri]::EscapeDataString($Branch)
    "https://github.com/$Archive/compare/$Base...${ImportBranch}?expand=1"
}

function Publish-Import([string]$Archive, [string]$Branch, [string]$ImportBranch) {
    Step "Publishing $ImportBranch for review"
    & git fetch origin $Branch; Check "git fetch"
    & git rebase --committer-date-is-author-date "origin/$Branch"; Check "git rebase"
    & git push -u origin "HEAD:refs/heads/$ImportBranch"; Check "git push"

    if (Get-Command gh -CommandType Application -ErrorAction SilentlyContinue) {
        try {
            & gh auth status --hostname github.com *> $null
            if ($LASTEXITCODE -eq 0) {
                $Title = if ($DmojHandle) { "Import competitive programming submissions" } else { "Import SPOJ/VNOJ submissions" }
                & gh pr create --repo $Archive --base $Branch --head $ImportBranch `
                    --title $Title `
                    --body "One-time cp-sync import. Review the archived solutions, statements, and submission timestamps before merging."
                if ($LASTEXITCODE -eq 0) { return }
            }
        } catch {
            Write-Warning "GitHub CLI could not open the pull request."
        }
    }
    Write-Host "Open a pull request: $(Get-ImportCompareUrl $Archive $Branch $ImportBranch)"
}

$Judges = [ordered]@{}
$DmojBrowser = $DmojHandle -and ($Browser -or $CdpUrl)
if ($SpojHandle) { $Judges["spoj"] = @{ Handle = $SpojHandle; Login = "https://www.spoj.com/login/" } }
if ($VnojHandle) { $Judges["vnoj"] = @{ Handle = $VnojHandle; Login = "https://oj.vnoi.info/accounts/login/" } }
if ($DmojHandle) {
    $Judges["dmoj"] = @{ Handle = $DmojHandle }
    if ($DmojBrowser) { $Judges["dmoj"].Login = "https://dmoj.ca/accounts/login/" }
}
if (-not $Judges.Count) { throw "Pass at least one of -SpojHandle, -VnojHandle, or -DmojHandle (your username on the judge, not the display name)." }
if ($Archive -notmatch '^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$') { throw "-Archive must look like owner/repository." }

$DmojToken = $null
if ($DmojHandle -and [string]::IsNullOrWhiteSpace($env:DMOJ_TOKEN)) {
    $DmojToken = Read-Host "DMOJ API token for $DmojHandle (Edit Profile; omit the Bearer prefix)" -AsSecureString
    if (-not $DmojToken.Length) { throw "DMOJ requires an API token. Get it from https://dmoj.ca/edit/profile/." }
}

function Invoke-Sync([string]$Name, [switch]$Preview) {
    $ArgsForSync = @("-m", "cp_sync", "--config", $Configs[$Name], "--workspace", $Directory)
    if ($Preview) { $ArgsForSync += "--dry-run" }
    if ($Name -eq "dmoj" -and $null -ne $DmojToken) {
        $PreviousToken = $env:DMOJ_TOKEN
        try {
            $env:DMOJ_TOKEN = [System.Net.NetworkCredential]::new("", $DmojToken).Password
            & $Python @ArgsForSync
        } finally {
            $env:DMOJ_TOKEN = $PreviousToken
        }
    } else {
        & $Python @ArgsForSync
    }
}

Step "Checking Python 3.11+ and Git"
& py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))"
if ($LASTEXITCODE -ne 0) { throw "Install Python 3.11+ from https://www.python.org/downloads/windows/ (keep the py launcher)." }
& git --version; Check "git --version"

$Tool = Join-Path $env:LOCALAPPDATA "cp-sync"
$env:CP_SYNC_DEBUG_DIR = Join-Path $Tool "debug"
$env:CP_SYNC_INTERACTIVE = "1"
$Python = Join-Path $Tool "venv\Scripts\python.exe"
$Package = if ($SpojHandle -or $VnojHandle -or $DmojBrowser) { "cp-sync[browser]" } else { "cp-sync" }
Step "Installing $Package ($Ref) into $Tool"
if (-not (Test-Path $Python)) { & py -3 -m venv (Join-Path $Tool "venv"); Check "venv creation" }
& $Python -m pip install --quiet --upgrade pip; Check "pip upgrade"
& $Python -m pip install --quiet --upgrade "$Package @ git+https://github.com/ThanhNguyxnOrg/cp-sync@$Ref"; Check "cp-sync install"
& $Python -m pip install --quiet --force-reinstall --no-deps "cp-sync @ git+https://github.com/ThanhNguyxnOrg/cp-sync@$Ref"; Check "cp-sync reinstall"
$Channel = ""
$BrowserArgs = @()
if ($CdpUrl -and $Browser) { throw "Pass either -Browser or -CdpUrl, not both." }
if ($CdpUrl -and $CdpUrl -notmatch '^(http|ws)://(127\.0\.0\.1|localhost|\[::1\]):\d+(/.*)?$') {
    throw "-CdpUrl must be a local address such as http://127.0.0.1:9222."
}
if ($Package -eq "cp-sync[browser]" -and -not $CdpUrl) {
    if (-not $Browser -and -not [Console]::IsInputRedirected) {
        $Installed = @(& $Python -m cp_sync.browser --list-channels); Check "Detect installed browsers"
        if ($Installed.Count) {
            $Choices = @("chromium") + $Installed
            Write-Host "Choose a browser for the dedicated cp-sync profile:"
            for ($i = 0; $i -lt $Choices.Count; $i++) { Write-Host "  $($i+1). $($Choices[$i])" }
            $Choice = Read-Host "Browser [1]"
            if ($Choice) {
                $Index = 0
                if (-not [int]::TryParse($Choice, [ref]$Index) -or $Index -lt 1 -or $Index -gt $Choices.Count) {
                    throw "Choose a browser number from the list."
                }
                $Browser = $Choices[$Index - 1]
            }
        }
    }
    if ($Browser -and $Browser -ne "chromium") {
        $Channel = $Browser.ToLowerInvariant()
        $BrowserArgs = @("--channel", $Channel)
    } else {
        & $Python -m playwright install chromium; Check "Chromium install"
    }
}

Step "Preparing $Archive in $Directory"
if (-not (Test-Path (Join-Path $Directory ".git"))) {
    & git clone "https://github.com/$Archive.git" $Directory; Check "git clone"
}
Set-Location -LiteralPath $Directory
if ((git remote get-url origin) -notmatch "[:/]$([regex]::Escape($Archive))(\.git)?$") {
    throw "$Directory exists but its origin is not $Archive. Pass -Directory with another path."
}
if (git status --porcelain) { throw "$Directory has uncommitted changes. Commit or stash them first." }
& git fetch origin $Branch; Check "git fetch"
$ImportBranch = "cp-sync/import-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
if ($ImportBranch -ceq $Branch) { throw "The import branch must differ from the base branch." }
& git switch --create $ImportBranch "origin/$Branch"; Check "git switch"

if (-not $AuthorName) { $AuthorName = (git config user.name) }
if (-not $AuthorEmail) { $AuthorEmail = (git config user.email) }
if (-not $AuthorName -or -not $AuthorEmail) {
    throw "Set -AuthorName and -AuthorEmail (for GitHub: <id>+<login>@users.noreply.github.com), or git config user.name/user.email."
}

$Configs = [ordered]@{}
foreach ($Name in $Judges.Keys) {
    $Judge = $Judges[$Name]
    $Config = Join-Path $Tool "import-$Name.yml"
    $Lines = @(
        "author_name: '$($AuthorName -replace "'", "''")'"
        "author_email: '$AuthorEmail'"
        "fail_on_judge_error: true"
    )
    if ($Name -eq "dmoj") { $Lines += "statement_image_limit: 0" }
    $Lines += @("judges:", "  ${Name}:", "    handle: '$($Judge.Handle)'", "    mode: best")
    if ($Judge.Login -and $CdpUrl) {
        Step "Sign in to $Name as $($Judge.Handle) in your own browser"
        Write-Host "Open $($Judge.Login) in the browser listening on $CdpUrl and sign in, then press Enter here."
        [void](Read-Host "Press Enter when signed in")
        $Lines += "    browser_cdp_url: '$CdpUrl'"
    } elseif ($Judge.Login) {
        $ProfileDir = Join-Path $Tool "profiles\$Name"
        if ($Channel) { $ProfileDir += "-$Channel" }
        Step "Sign in to $Name as $($Judge.Handle)"
        Write-Host "A browser window opens. Sign in, then come back here and press Enter."
        Write-Host "If you are already signed in from a previous run, just press Enter."
        & $Python -m cp_sync.browser $ProfileDir $Judge.Login @BrowserArgs; Check "Browser sign-in"
        $Lines += @(
            "    browser_profile: '$ProfileDir'"
            "    browser_headless: $(if ($Headless) { 'true' } else { 'false' })"
        )
        if ($Channel) { $Lines += "    browser_channel: '$Channel'" }
    }
    [IO.File]::WriteAllText($Config, ($Lines -join "`n") + "`n", [Text.UTF8Encoding]::new($false))
    $Configs[$Name] = $Config
}

Step "Preview (nothing is written yet)"
$Ready = @()
foreach ($Name in $Configs.Keys) {
    $Output = Invoke-Sync $Name -Preview
    $PreviewExit = $LASTEXITCODE
    $Output | Write-Host
    $Blocked = $Output -cmatch "^WARNING: ${Name}: .*(Cloudflare challenge|HTTP 403)"
    if ($PreviewExit -eq 0 -and -not $Blocked -and ($Output -cmatch "^Would archive platforms/$Name/")) {
        $Ready += $Name
    } else {
        Write-Warning "Skipping ${Name}: preview did not verify new accessible submissions."
    }
}
if (-not $Ready.Count) { Write-Host "Nothing new to archive."; exit 0 }
if (-not (Confirm "Archive these submissions now?")) { Write-Host "Stopped. No submissions were archived."; exit 0 }

$Before = git rev-parse HEAD
Step "Archiving (one local commit per submission)"
foreach ($Name in $Ready) {
    Invoke-Sync $Name; Check "$Name sync"
}
$New = @(git rev-list "$Before..HEAD")
Write-Host "`n$($New.Count) new commit(s):"
git log --format="%h %ad %s" --date=iso "$Before..HEAD"
if (-not $New.Count) { Write-Host "Nothing new to push."; exit 0 }

if ($NoPush -or -not (Confirm "Push $($New.Count) commit(s) to $ImportBranch and open a pull request into $Branch?")) {
    Write-Host "`nNot pushed. Review $ImportBranch in $Directory. When ready, run:"
    Write-Host "git push -u origin $ImportBranch"
    Write-Host "Then open a pull request: $(Get-ImportCompareUrl $Archive $Branch $ImportBranch)"
    exit 0
}
Publish-Import $Archive $Branch $ImportBranch
