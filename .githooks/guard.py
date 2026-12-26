"""Local publication safeguards for the public software repository."""
import re
import subprocess
import sys

PUBLIC = re.compile(
    r"(?:AGENTS\.md|CONTRIBUTING\.md|LICENSE|README\.md|SECURITY\.md|"
    r"nyfi-mcp|check-release|\.gitignore|\.github/workflows/test\.yml|"
    r"\.githooks/(?:guard\.py|pre-commit|pre-push)|"
    r"nyfi/(?:[a-z_]+\.py|board\.html)|tests/test_[a-z_]+\.py|docs/[A-Za-z_-]+\.md)"
)
SENSITIVE = re.compile(
    r"(?i)(?:/(?:home|users)/[^/\s]+/|[a-z]:\\users\\[^\\]+\\|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|github_pat_[\w]{20,}|gh[pousr]_\w{20,}|"
    r"sk-[\w-]{20,}|AKIA[0-9A-Z]{16}|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|"
    r"\b(?:10|192\.168)\.\d{1,3}\.\d{1,3}(?:\.\d{1,3})?\b)"
)
IDENTITY = "NYFI Contributors <contributors" + "@nyfi.invalid>"
OBJECT_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


class PrivacyError(ValueError):
    """A publication boundary failed without exposing the rejected content."""


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.PIPE)


def require(condition, reason):
    if not condition:
        raise PrivacyError(reason)


def inspect_content(data):
    require(len(data) <= 150_000 and b"\0" not in data, "Unexpected binary or large file.")
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise PrivacyError("Expected UTF-8 public text.") from None
    require(not SENSITIVE.search(text), "Possible private path, email, address or secret.")


def tree(ref):
    for entry in git("ls-tree", "-rz", ref).split(b"\0"):
        if not entry:
            continue
        info, path = entry.split(b"\t", 1)
        mode, kind, object_id = info.decode().split()
        require(PUBLIC.fullmatch(path.decode()) and mode in ("100644", "100755")
                and kind == "blob", "Unexpected path or file type.")
        inspect_content(git("cat-file", "blob", object_id))


def staged():
    for role in ("AUTHOR", "COMMITTER"):
        identity = git("var", f"GIT_{role}_IDENT").decode()
        require(identity.startswith(IDENTITY + " "), "Set the repository-local project identity.")
    tree(git("write-tree").decode().strip())


def inspect_commit(ref):
    headers, message = git("cat-file", "commit", ref).split(b"\n\n", 1)
    lines = headers.decode().splitlines()
    for role in ("author", "committer"):
        identities = [line for line in lines if line.startswith(role + " ")]
        require(len(identities) == 1 and identities[0].startswith(role + " " + IDENTITY + " "),
                "Unexpected public identity.")
    require(all(line.startswith(("tree ", "parent ", "author ", "committer ")) for line in lines),
            "Check signing or other commit metadata before publishing.")
    inspect_content(message)
    tree(ref)


def push(lines):
    checked = set()
    for line in lines:
        fields = line.split()
        require(len(fields) == 4, "Malformed push update.")
        local, object_id, remote, before = fields
        require(local == remote == "refs/heads/main", "Only main is configured for publication.")
        require(OBJECT_ID.fullmatch(object_id) and OBJECT_ID.fullmatch(before)
                and len(object_id) == len(before), "Invalid push object IDs.")
        require(set(object_id) != {"0"}, "Refusing branch deletion.")
        refs = [object_id] if set(before) == {"0"} else [object_id, "^" + before]
        for ref in git("rev-list", *refs).decode().splitlines():
            if ref not in checked:
                inspect_commit(ref)
                checked.add(ref)


def main(args):
    try:
        if args == ["staged"]:
            staged()
        elif args == ["push"]:
            push(sys.stdin)
        elif len(args) == 2 and args[0] == "tree":
            tree(args[1])
        else:
            raise PrivacyError("Expected staged, push or tree REF.")
    except PrivacyError as error:
        sys.exit("Privacy check failed. " + str(error))
    except (OSError, subprocess.CalledProcessError, UnicodeError, ValueError):
        sys.exit("Privacy check failed. Could not inspect repository metadata.")


if __name__ == "__main__":
    main(sys.argv[1:])
