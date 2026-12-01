#!/bin/sh
# Fetch the page's vendored web dependencies into vendor/ (gitignored: ~27 MB of wasm and model weights
# do not belong in the repo). Nothing is installed on the host and no Node is needed: the npm packages are
# plain tarballs from the registry. All three are licence-clean, verified from primary text at adoption
# (2026-09-07):
#   three                   0.169.0  MIT         the version asset-studio's viewer-core pins
#   @pixiv/three-vrm        3.5.5    MIT         same
#   @mediapipe/tasks-vision 0.10.14  Apache-2.0  code AND released weights — the inverse of the AMASS
#                                                pattern: the entity owning the restricted corpus grants
#                                                the permissive licence (WI 923).
#
# three and three-vrm are fetched and pinned exactly as ../vrm_gate/fetch_vendor.sh fetches them. The
# tasks-vision hash was checked against the registry's dist.integrity on 2026-12-01; Google publishes no
# checksum for face_landmarker.task, whose hash is of the file as fetched on 2026-12-01, byte-identical
# to the copy fetched on 2026-09-07. A mismatch stops the script before anything is unpacked.
set -eu
cd "$(dirname "$0")"
rm -rf vendor.tmp && mkdir vendor.tmp

fetch() { # url sha256 name
  curl -fsSL -o "vendor.tmp/$3" "$1"
  echo "$2  vendor.tmp/$3" | sha256sum -c - >/dev/null || { echo "sha256 mismatch for $3 — not unpacking" >&2; exit 1; }
}

fetch https://registry.npmjs.org/three/-/three-0.169.0.tgz \
  c86d0937570fb425d981e156ddf919c43dbc45d4e91fd7c8dd0de56723b3ec71 three.tgz
fetch https://registry.npmjs.org/@pixiv/three-vrm/-/three-vrm-3.5.5.tgz \
  6f0102f987bc8abc9b9e78ef5b3259ea9f0dc51e30bf51d32aea6218394ea755 three-vrm.tgz
fetch https://registry.npmjs.org/@mediapipe/tasks-vision/-/tasks-vision-0.10.14.tgz \
  3122ba7a70d414ffbb3a1bd194c370594a1bf1c90e467c375a5b8bd25be2c004 tasks-vision.tgz
fetch https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task \
  64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff face_landmarker.task

mkdir -p vendor.tmp/three/examples/jsm vendor.tmp/unpack
tar -xzf vendor.tmp/three.tgz -C vendor.tmp/unpack
cp vendor.tmp/unpack/package/build/three.module.js vendor.tmp/three/
cp vendor.tmp/unpack/package/LICENSE vendor.tmp/three/
cp -r vendor.tmp/unpack/package/examples/jsm/loaders vendor.tmp/unpack/package/examples/jsm/utils \
  vendor.tmp/unpack/package/examples/jsm/controls vendor.tmp/three/examples/jsm/
rm -rf vendor.tmp/unpack && mkdir vendor.tmp/unpack
tar -xzf vendor.tmp/three-vrm.tgz -C vendor.tmp/unpack
cp vendor.tmp/unpack/package/lib/three-vrm.module.js vendor.tmp/
cp vendor.tmp/unpack/package/LICENSE vendor.tmp/three-vrm.LICENSE
rm -rf vendor.tmp/unpack && mkdir vendor.tmp/unpack
tar -xzf vendor.tmp/tasks-vision.tgz -C vendor.tmp/unpack
mv vendor.tmp/unpack/package vendor.tmp/mediapipe
rm -rf vendor.tmp/unpack vendor.tmp/*.tgz

rm -rf vendor && mv vendor.tmp vendor
echo "vendor/ ready ($(du -sh vendor | cut -f1))"
