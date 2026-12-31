# Use a single local build at a time. The window and package require macOS.
.NOTPARALLEL:
.PHONY: all setup binaries engine cli desktop-deps desktop connector connector-check connector-device connector-bundle link-window seed check system core-processes processes portable test bundle bench gallery scenes matrix dmg dist dist-linux
PYTHON := /usr/bin/python3 -B
BLOOD := ../scripts/blood
ifeq ($(shell uname -s),Darwin)
VOICE := --voice build/voice.wav
else
VOICE := --archive-only
endif

all: bundle

setup:
	./scripts/setup
	mkdir -p build

engine: setup
	cd engine && $(BLOOD) build --release -o ../build/wblood-engine

cli: setup
	cd cli && $(BLOOD) build --release -o ../build/wblood

# A frozen fetch can verify the lock only after the local cache has its receipts.
desktop-deps: setup
	cd desktop && $(BLOOD) pkg fetch && $(BLOOD) --frozen pkg fetch

desktop: desktop-deps
	@test "$$(uname -sm)" = "Darwin arm64" || { echo "The window needs an Apple silicon Mac. Use ./scripts/local portable for headless checks." >&2; exit 1; }
	cd desktop && $(BLOOD) build --release -o ../build/WhatsBloodUI

# Go would otherwise build for the Mac it runs on. bundle.sh rejects anything newer than Info.plist says.
connector: setup
	./scripts/connector-build
	cd connector && MACOSX_DEPLOYMENT_TARGET=15.0 ../scripts/connector-go build -buildvcs=false -trimpath -o ../build/wblood-connector .

connector-check:
	./scripts/connector-build test
	cd connector && ../scripts/connector-go vet ./... && ../scripts/connector-go test -count=1 ./...

# Both real helpers against a device that exists only in the test. No account and no outside network.
connector-device: connector
	cd connector && WBLOOD_TEST_WACLI="$(CURDIR)/build/wblood-wacli" ../scripts/connector-go test -count=1 ./...
	$(PYTHON) packaging/connector/test_connector.py
ifeq ($(shell uname -s),Linux)
	$(PYTHON) qa/linked_device.py
endif

binaries: engine cli desktop connector

seed: setup
	@if [ ! -s build/seed.sqlite ] || { [ "$(VOICE)" != "--archive-only" ] && ! cmp -s fixtures/voice.wav build/voice.wav; } || \
		[ fixtures/seed.py -nt build/seed.sqlite ] || [ fixtures/chats.py -nt build/seed.sqlite ] || \
		[ fixtures/scenes.py -nt build/seed.sqlite ]; then \
		$(PYTHON) fixtures/seed.py --output build/seed.sqlite $(VOICE); \
	fi

check: desktop-deps connector-check
	@set -e; for target in engine cli desktop; do \
		echo "Checking $$target"; \
		(cd "$$target" && $(BLOOD) check && $(BLOOD) lint && $(BLOOD) test); \
	done

system: engine cli seed
	$(PYTHON) qa/test_system.py -v
	$(PYTHON) qa/test_agent_flows.py -v
	$(PYTHON) qa/test_management.py -v
	$(PYTHON) qa/test_message_actions.py -v
	$(PYTHON) qa/test_search_dates.py -v
	$(PYTHON) qa/test_voice.py -v
	$(PYTHON) qa/test_plugins.py -v
	$(PYTHON) qa/test_kit_files.py -v

bundle: binaries seed
	./packaging/bundle.sh
	codesign --verify --strict --deep build/WhatsBlood.app

connector-bundle: bundle
	$(PYTHON) qa/connector_bundle.py

link-window: connector desktop-deps
	@set -e; ui=$$(mktemp -d /tmp/wblood-link-ui.XXXXXX); \
		trap 'rm -rf -- "$$ui"' EXIT; trap 'exit 130' HUP INT TERM; \
		$(PYTHON) qa/link_window.py --keep "$$ui/link-window"; \
		$(PYTHON) qa/link_roundtrip.py --ui "$$ui/link-window"

core-processes: engine cli seed connector-device
	$(CC) -O2 -Wall -Wextra -Wshadow -Werror qa/endpoints.c packaging/src/endpoints.c -o build/endpoints
	./build/endpoints
	$(CC) -O2 -Wall -Wextra -Werror qa/settings_io.c -o build/settings-io
	./build/settings-io
	$(CC) -O2 -Wall -Wextra -Werror -pthread qa/thumb_queue.c -o build/thumb-queue
	./build/thumb-queue
	$(CC) -O2 -Wall -Wextra -Wshadow -Werror packaging/tests/mock_connector.c -o build/mock-connector
	$(CC) -O2 -Wall -Wextra -Werror qa/connector_io.c packaging/src/connector.c packaging/src/endpoints.c -o build/connector-io
	./build/connector-io build/mock-connector
	$(PYTHON) fixtures/test_seed.py
	$(PYTHON) engine/tests/test_engine.py
	$(PYTHON) cli/tests/process_test.py

processes: core-processes
	@test "$$(uname -sm)" = "Darwin arm64" || { echo "The remaining tests need the macOS app, native frameworks and codesign. Use ./scripts/local portable on Linux." >&2; exit 1; }
	./packaging/tests/run.sh

portable: check system core-processes
	$(PYTHON) qa/archive.py --direct
	$(PYTHON) qa/bench.py
ifeq ($(shell uname -s),Linux)
	$(PYTHON) -I qa/linux_session.py -v
	$(PYTHON) qa/once.py
	$(PYTHON) qa/headless.py --no-window
	$(PYTHON) qa/archive.py
endif

test: check system processes bundle connector-bundle link-window
	./qa/native_window.sh
	./qa/clips.sh
	./qa/storage.sh
	$(PYTHON) qa/once.py
	$(PYTHON) qa/test_plugins.py -v Sessions.test_once_needs_no_running_session
	$(PYTHON) qa/headless.py
	$(PYTHON) qa/archive.py
	$(PYTHON) qa/no_focus.py
	$(PYTHON) qa/desktop.py verify
	$(PYTHON) qa/desktop.py setup
	$(PYTHON) qa/coexist.py
	$(PYTHON) qa/preferences.py
	$(PYTHON) qa/customization.py
	$(PYTHON) qa/voice_desktop.py
	$(PYTHON) qa/thumbnails.py
	$(PYTHON) qa/recorded.py
	$(PYTHON) qa/pictures.py
	$(PYTHON) qa/all_chats.py
	$(PYTHON) qa/resume.py
	$(PYTHON) qa/interrupted.py

bench: bundle
	$(PYTHON) qa/bench.py --ui
	$(PYTHON) qa/bench.py --bundle

gallery: binaries seed
	$(PYTHON) qa/desktop.py gallery

scenes: binaries seed
	$(PYTHON) qa/desktop.py scenes

matrix: binaries seed
	$(PYTHON) qa/desktop.py matrix

.tools/dmg/.ready: packaging/dmg/requirements.txt
	$(PYTHON) -m pip --disable-pip-version-check install --only-binary=:all: --require-hashes \
		--target .tools/dmg --upgrade -r $<
	touch $@

dmg: bundle connector-bundle .tools/dmg/.ready
	PYTHONPATH=.tools/dmg $(PYTHON) qa/dmg.py

dist: bundle connector-bundle
	$(PYTHON) qa/distribution.py

dist-linux: engine cli
	./packaging/linux.sh
