#!/usr/bin/env bash
# Stop a release before anything is built: the checkout must be the tag, the tag must be the version
# in pyproject.toml, and its commit must be on main.
# Usage: check-tag.sh v0.1.0   (in a checkout with the whole history)
set -euo pipefail

TAG="${1:?tag required, for example v0.1.0}"
fail() {
    echo "::error::$1"
    exit 1
}

VERSION="$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml)"
[ -n "$VERSION" ] || fail "no version found in pyproject.toml"
[ "$TAG" = "v$VERSION" ] || fail "the tag $TAG is not the version $VERSION of pyproject.toml"

TAGGED="$(git rev-parse --verify --quiet "refs/tags/$TAG^{commit}")" || fail "there is no tag $TAG"
[ "$TAGGED" = "$(git rev-parse HEAD)" ] || fail "the checkout is not the commit of the tag $TAG"
git rev-parse --verify --quiet refs/remotes/origin/main >/dev/null || fail "origin/main is not in this checkout"
git merge-base --is-ancestor "$TAGGED" refs/remotes/origin/main || fail "the commit of the tag $TAG is not on main"

echo "tag $TAG: version $VERSION, commit $TAGGED, on main"
