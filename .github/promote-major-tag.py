import json
import os
import re
import subprocess
from pathlib import Path

STABLE = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


def version(tag):
    match = STABLE.fullmatch(tag)
    return tuple(map(int, match.groups())) if match else None


def api(path, *, method="GET", body=None, paginate=False):
    command = ["gh", "api", "--method", method, path]
    if paginate:
        command += ["--paginate", "--slurp"]
    if body is not None:
        command += ["--input", "-"]
    return json.loads(subprocess.run(command, check=True, text=True, stdout=subprocess.PIPE,
                                     input=json.dumps(body) if body is not None else None).stdout)


def promote(repository, release, request=api):
    event_version = version(release["tag_name"])
    if release["draft"] or release["prerelease"] or event_version is None:
        return

    major = event_version[0]
    prefix = f"repos/{repository}"
    pages = request(f"{prefix}/releases?per_page=100", paginate=True)
    releases = []
    for page in pages:
        for item in page:
            tag = item["tag_name"]
            if (not item["draft"] and not item["prerelease"]
                    and (candidate := version(tag)) is not None and candidate[0] == major):
                releases.append((candidate, tag))
    if not releases or event_version > max(releases)[0]:
        raise RuntimeError("Published release is not yet visible in the GitHub Releases API")
    _, tag = max(releases)

    target = request(f"{prefix}/git/ref/tags/{tag}")["object"]
    for _ in range(8):
        if target["type"] != "tag":
            break
        target = request(f'{prefix}/git/tags/{target["sha"]}')["object"]
    if target["type"] != "commit":
        raise RuntimeError(f"{tag} does not resolve to a commit")

    alias = f"v{major}"
    alias_ref = f"refs/tags/{alias}"
    refs = request(f"{prefix}/git/matching-refs/tags/{alias}")
    current = next((item["object"] for item in refs if item["ref"] == alias_ref), None)
    sha = target["sha"]
    if current is None:
        request(f"{prefix}/git/refs", method="POST", body={"ref": alias_ref, "sha": sha})
    elif current["type"] == "commit" and current["sha"] == sha:
        print(f"{alias} already points to {tag} ({sha})")
        return
    else:
        request(f"{prefix}/git/refs/tags/{alias}", method="PATCH", body={"sha": sha, "force": True})
    print(f"Promoted {alias} to {tag} ({sha})")


if __name__ == "__main__":
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    promote(os.environ["GITHUB_REPOSITORY"], event["release"])
