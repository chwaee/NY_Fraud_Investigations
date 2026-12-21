"""Optional defense in depth for a public code-only repository."""
import re
import subprocess
import sys

PUBLIC = re.compile(
    r"(?:AGENTS\.md|LICENSE|README\.md|nyfi-mcp|check-release|\.gitignore|"
    r"\.github/workflows/test\.yml|\.githooks/(?:guard\.py|pre-commit|pre-push)|"
    r"nyfi/(?:[a-z_]+\.py|board\.html)|tests/test_[a-z_]+\.py|docs/[A-Za-z_-]+\.md)"
)
SENSITIVE = re.compile(
    r"(?i)(?:/(?:home|users)/[^/\s]+/|[a-z]:\\users\\[^\\]+\\|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|github_pat_[\w]{20,}|gh[pousr]_\w{20,}|"
    r"sk-[\w-]{20,}|AKIA[0-9A-Z]{16}|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|"
    r"\b(?:10|192\.168)\.\d{1,3}\.\d{1,3}(?:\.\d{1,3})?\b)"
)
IDENTITY = "NYFI Contributors <contributors" + "@nyfi.invalid>"


def git(*args):
    return subprocess.check_output(["git", *args])


def require(ok, reason):
    if not ok:
        sys.exit("Privacy check failed. " + reason)


def inspect_content(data):
    require(len(data) <= 150_000 and b"\0" not in data, "Unexpected binary or large file.")
    require(not SENSITIVE.search(data.decode("utf-8")), "Possible private path, email, address or secret.")


def tree(ref):
    entries = git("ls-tree", "-rz", ref)
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        info, path = entry.split(b"\t", 1)
        mode, kind, oid = info.decode().split()
        require(PUBLIC.fullmatch(path.decode()) and mode in ("100644", "100755")
                and kind == "blob", "Unexpected path or file type.")
        inspect_content(git("cat-file", "blob", oid))


def staged():
    for role in ("AUTHOR", "COMMITTER"):
        ident = git("var", f"GIT_{role}_IDENT").decode()
        require(ident.startswith(IDENTITY + " "), "Set the repository-local project identity.")
    tree(git("write-tree").decode().strip())


def push(lines):
    checked = set()
    for line in lines:
        local, oid, remote, before = line.split()
        require(remote == "refs/heads/main", "Only main is configured for publication.")
        require(set(oid) != {"0"}, "Refusing branch deletion.")
        refs = [oid] if set(before) == {"0"} else [oid, "^" + before]
        for ref in git("rev-list", *refs).decode().splitlines():
            if ref in checked:
                continue
            checked.add(ref)
            headers, msg = git("cat-file", "commit", ref).split(b"\n\n", 1)
            for role in ("author", "committer"):
                lines_for_role = [s for s in headers.decode().splitlines() if s.startswith(role + " ")]
                require(len(lines_for_role) == 1 and lines_for_role[0].startswith(role + " " + IDENTITY + " "),
                        "Unexpected public identity.")
            require(b"gpgsig " not in headers, "Check signing metadata before publishing.")
            inspect_content(msg)
            tree(ref)


if __name__ == "__main__":
    if sys.argv[1:] == ["staged"]:
        staged()
    elif sys.argv[1:] == ["push"]:
        push(sys.stdin)
    else:
        sys.exit("Expected staged or push")
