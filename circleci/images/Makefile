# config variables
DOCKER_REPO ?= ghcr.io/citusdata
VERSIONS_FILE := ../../versions.json
VERSIONS_SCRIPT := ../../.github/scripts/versions.py
VERSIONS_PY := python3 $(VERSIONS_SCRIPT)
VERSIONS_MK := .versions.mk

# auto generated variables
ifdef RELEASE
	TAG_SUFFIX := $(shell $(VERSIONS_PY) tag-suffix --release)
else
	TAG_SUFFIX := $(shell $(VERSIONS_PY) tag-suffix)
endif
ifeq ($(TAG_SUFFIX),)
$(error Failed to compute image tag suffix)
endif

$(VERSIONS_MK): $(VERSIONS_FILE) $(VERSIONS_SCRIPT)
	@$(VERSIONS_PY) make-vars $(VERSIONS_FILE) --output $@

include $(VERSIONS_MK)

# Upgrade test baselines now live in ../../versions.json (upgrade_test_pg and upgrade_from).
# PG19 is excluded from upgrade_test_pg because no Citus release supports it yet.
# PG17: Latest minor version of Citus 13.
# PG18: Latest minor version of Citus 14.

# Function to get Citus versions for a specific PG major version
get_citus_versions = $(CITUS_UPGRADE_VERSIONS_$(1))

# Function to get the last Citus version for a specific PG major version
get_last_citus_version = $(lastword $(CITUS_UPGRADE_VERSIONS_$(1)))

# code below creates targets for all postgres versions in PG_VERSIONS
define make-image-targets
# $1 = PG_VERSION_CLEAN (target names and image tags, e.g. 19rc1)
# $2 = PG_MAJOR (e.g. 19)
# $3 = PG_APT_VERSION (apt package version in Dockerfiles, e.g. 19~rc1)

build-extbuilder-$1:
	docker build \
		extbuilder/ \
		-f extbuilder/Dockerfile \
		--build-arg=PG_VERSION=$3 \
		--build-arg=PG_MAJOR=$2 \
		--tag=${DOCKER_REPO}/extbuilder:$1${TAG_SUFFIX}

build-all:: build-extbuilder-$1

build-extbuilder-all:: build-extbuilder-$1

push-extbuilder-$1: build-extbuilder-$1
	docker push ${DOCKER_REPO}/extbuilder:$1${TAG_SUFFIX}

push-all:: push-extbuilder-$1

push-extbuilder-all:: push-extbuilder-$1

build-exttester-$1:
	docker build . \
		-f exttester/Dockerfile \
		--build-arg=PG_VERSION=$3 \
		--build-arg=PG_MAJOR=$2 \
		--build-arg=PG_VERSION_CLEAN=$1 \
		--build-arg=CITUS_VERSION="$(call get_last_citus_version,$2)" \
		--tag=${DOCKER_REPO}/exttester:$1${TAG_SUFFIX}

build-all:: build-exttester-$1

build-exttester-all:: build-exttester-$1

push-exttester-$1: build-exttester-$1
	docker push ${DOCKER_REPO}/exttester:$1${TAG_SUFFIX}

push-all:: push-exttester-$1

push-exttester-all:: push-exttester-$1

build-failtester-$1:
	docker build \
		failtester/ \
		-f failtester/Dockerfile \
		--build-arg=PG_VERSION=$3 \
		--build-arg=PG_MAJOR=$2 \
		--tag=${DOCKER_REPO}/failtester:$1${TAG_SUFFIX}

build-all:: build-failtester-$1

build-failtester-all:: build-failtester-$1

push-failtester-$1: build-failtester-$1
	docker push ${DOCKER_REPO}/failtester:$1${TAG_SUFFIX}

push-all:: push-failtester-$1

push-failtester-all:: push-failtester-$1
endef

# call make-image-targets for every version in PG_VERSIONS
add-targets = $(eval $(call $(1),$(2),$(PG_MAJOR_$(2)),$(PG_APT_$(2))))
$(foreach ver,$(PG_VERSIONS),$(call add-targets,make-image-targets,$(ver)))

define make-citus-upgrade-targets
# $1 = PG_VERSION_CLEAN
# $2 = PG_MAJOR
# $3 = PG_APT_VERSION

build-citusupgradetester-$1:
	docker build \
		citusupgradetester/ \
		-f citusupgradetester/Dockerfile \
		--build-arg=PG_VERSION=$3 \
		--build-arg=PG_MAJOR=$2 \
		--build-arg=CITUS_VERSIONS="$(call get_citus_versions,$2)" \
		--tag=${DOCKER_REPO}/citusupgradetester:$1${TAG_SUFFIX}

build-all:: build-citusupgradetester-$1
build-citusupgradetester-all:: build-citusupgradetester-$1

push-citusupgradetester-$1: build-citusupgradetester-$1
	docker push ${DOCKER_REPO}/citusupgradetester:$1${TAG_SUFFIX}

push-all:: push-citusupgradetester-$1
push-citusupgradetester-all:: push-citusupgradetester-$1
endef

build-citusupgradetester-all::
push-citusupgradetester-all::
$(foreach ver,$(CITUS_UPGRADE_PG_VERSIONS),$(call add-targets,make-citus-upgrade-targets,$(ver)))


# pg upgrade image is 1 global image
build-pgupgradetester:
	docker build \
		pgupgradetester/ \
		-f pgupgradetester/Dockerfile \
		--build-arg=PG_VERSIONS="${PG_APT_VERSIONS}" \
		--tag=${DOCKER_REPO}/pgupgradetester:${PG_UPGRADE_TESTER_VERSION}${TAG_SUFFIX}

build-all:: build-pgupgradetester

push-pgupgradetester-all: build-pgupgradetester
	docker push ${DOCKER_REPO}/pgupgradetester:${PG_UPGRADE_TESTER_VERSION}${TAG_SUFFIX}

push-all:: push-pgupgradetester-all

# style checker image is 1 global image
build-stylechecker:
	docker build \
		stylechecker/ \
		-f stylechecker/Dockerfile \
		--build-arg=TOOLS_VERSION="${STYLE_CHECKER_TOOLS_VERSION}" \
		--tag=${DOCKER_REPO}/stylechecker:${STYLE_CHECKER_TOOLS_VERSION}${TAG_SUFFIX}

build-all:: build-stylechecker

push-stylechecker-all: build-stylechecker
	docker push ${DOCKER_REPO}/stylechecker:${STYLE_CHECKER_TOOLS_VERSION}${TAG_SUFFIX}

push-all:: push-stylechecker-all
