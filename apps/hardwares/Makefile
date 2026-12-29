REPOSITORY_ROOT := ../..
APP_DIR := apps/hardwares
APP_NAME := productions-hardwares
ENTRYPOINT := $(APP_DIR)/src/cli/main.py
CONFIG_JSON := $(APP_DIR)/src/leveling_testing/leveling_config.json
CONFIG_DEST := leveling_testing
COMPENSATION_TEMPLATE := $(APP_DIR)/src/leveling_testing/Templete.xlsx
PI_HOST ?= pi@raspberrypi.local
PI_DIR ?= productions-hardwares
PI_PYTHON ?= python3
PI_SSH ?= ssh
PI_NETWORK ?=
PI_MODE ?= auto
PI_ARCHIVE := raspberry_pi/dist/parallelism.tar.gz
pi_quote = '$(subst ','"'"',$(1))'
PI_REMOTE = cd $(call pi_quote,$(PI_DIR)) && PYTHONPATH=src .venv/bin/python -m raspberry_pi

ifeq ($(OS),Windows_NT)
	ADD_DATA_SEP := ;
	EXE_PATH := $(REPOSITORY_ROOT)/dist/$(APP_NAME).exe
else
	ADD_DATA_SEP := :
	EXE_PATH := $(REPOSITORY_ROOT)/dist/$(APP_NAME)
endif

PYINSTALLER_ARGS := \
	--onefile \
	--name $(APP_NAME) \
	--hidden-import cli.__version__ \
	--hidden-import leveling_testing.config \
	--hidden-import leveling_testing.type \
	--hidden-import leveling_testing.model.base \
	--hidden-import leveling_testing.report.report \
	--hidden-import leveling_testing.leveing_gantry \
	--hidden-import opentonrs_api.hardware_control.hardware_control \
	--hidden-import opentonrs_api.protocol_api.protocol_context \
	--hidden-import opentonrs_api.maintenance_api.jog \
	--hidden-import opentonrs_api.maintenance_api.maintenance_run \
	--add-data "$(CONFIG_JSON)$(ADD_DATA_SEP)$(CONFIG_DEST)" \
	$(ENTRYPOINT)

.DEFAULT_GOAL := run

.PHONY: run
run:
	cd $(REPOSITORY_ROOT) && uv run --package productions-hardwares productions-hardwares

.PHONY: parallelism-discover
parallelism-discover:
	cd $(REPOSITORY_ROOT) && uv run --package productions-hardwares productions-hardwares parallelism --discover

.PHONY: leveling
leveling:
	cd $(REPOSITORY_ROOT) && uv run --package productions-hardwares productions-hardwares leveling

.PHONY: simulate
simulate:
	cd $(REPOSITORY_ROOT) && uv run --package productions-hardwares productions-hardwares leveling --simulate --test all --robot-sn SIM-MAKE --robot-ip simulator

.PHONY: sync
sync:
	cd $(REPOSITORY_ROOT) && uv sync --package productions-hardwares

.PHONY: sync-build
sync-build:
	cd $(REPOSITORY_ROOT) && uv sync --package productions-hardwares --group build

.PHONY: build
build: sync-build
	cd $(REPOSITORY_ROOT) && uv run --package productions-hardwares pyinstaller $(PYINSTALLER_ARGS)
	@echo "Built executable: $(EXE_PATH)"

.PHONY: update-compensation
update-compensation:
	@if [ ! -f "$(REPOSITORY_ROOT)/$(COMPENSATION_TEMPLATE)" ]; then \
		echo "Error: compensation template not found: $(COMPENSATION_TEMPLATE)"; \
		exit 1; \
	fi
	cd $(REPOSITORY_ROOT) && uv run --package productions-hardwares python -m leveling_testing.convert_compensations

.PHONY: test
test:
	cd $(REPOSITORY_ROOT) && uv run --package productions-hardwares pytest -q $(APP_DIR)/tests

.PHONY: raspberry-pi-test
raspberry-pi-test:
	cd $(REPOSITORY_ROOT) && PYTHONPATH=$(APP_DIR):$(APP_DIR)/src uv run --package productions-hardwares --with-requirements $(APP_DIR)/raspberry_pi/requirements.txt --with httpx pytest -q $(APP_DIR)/raspberry_pi/tests

.PHONY: raspberry-pi-build
raspberry-pi-build:
	mkdir -p $(dir $(PI_ARCHIVE))
	LC_ALL=C COPYFILE_DISABLE=1 tar -czf $(PI_ARCHIVE) -T raspberry_pi/manifest.txt

PI_STAGE = set -e; command -v systemctl >/dev/null; mkdir -p -- $(call pi_quote,$(PI_DIR)); \
	cd $(call pi_quote,$(PI_DIR)); stage=$$(mktemp -d .upload.XXXXXXXX); \
	tar -xzf - -C "$$stage"; printf '%s' "$$stage"
PI_INSTALL = cd $(call pi_quote,$(PI_DIR)) && $(call pi_quote,$(PI_PYTHON))
PI_OPTIONS = --network=$(call pi_quote,$(PI_NETWORK)) --mode=$(call pi_quote,$(PI_MODE))

.PHONY: raspberry-pi-upload raspberry-pi-init
raspberry-pi-init: PI_OPTIONS += --init-clone
raspberry-pi-init raspberry-pi-upload: raspberry-pi-build
	@if [ "$@" = "raspberry-pi-init" ]; then \
		test "$(origin PI_HOST)" = "command line" && test -n $(call pi_quote,$(strip $(PI_HOST))) || \
			{ echo "Specify the cloned Pi: make raspberry-pi-init PI_HOST=user@host"; exit 1; }; \
		printf 'Replace the pairing key on cloned Pi %s? Type yes to continue: ' $(call pi_quote,$(PI_HOST)); \
		read -r answer && test "$$answer" = yes || { echo "Cancelled"; exit 1; }; \
	fi
	@set -e; stage=$$($(PI_SSH) -- $(call pi_quote,$(PI_HOST)) $(call pi_quote,$(PI_STAGE)) < "$(PI_ARCHIVE)"); \
		case "$$stage" in .upload.????????) ;; *) exit 1;; esac; \
		case "$$stage" in *[!a-zA-Z0-9.]*) exit 1;; esac; \
		$(PI_SSH) -tt -- $(call pi_quote,$(PI_HOST)) $(call pi_quote,$(PI_INSTALL))" $$stage/raspberry_pi/deploy.py "$(call pi_quote,$(PI_OPTIONS))
	@echo $(call pi_quote,Uploaded and started parallelism-controller on $(PI_HOST):$(PI_DIR))
	@$(if $(filter raspberry-pi-init,$@),$(MAKE) raspberry-pi-code)

.PHONY: raspberry-pi-code
raspberry-pi-code:
	@$(MAKE) -C $(REPOSITORY_ROOT) raspberry-pi-code PI_HOST=$(call pi_quote,$(PI_HOST))

.PHONY: raspberry-pi-status
raspberry-pi-status:
	$(PI_SSH) -tt -- $(call pi_quote,$(PI_HOST)) 'systemctl --no-pager --full status parallelism-controller.service'

.PHONY: raspberry-pi-fixtures
raspberry-pi-fixtures:
	$(PI_SSH) -- $(call pi_quote,$(PI_HOST)) $(call pi_quote,$(PI_REMOTE) fixtures)

PI_RUN = $(PI_REMOTE) test --test $(call pi_quote,$(TEST)) --robot-ip $(call pi_quote,$(ROBOT_IP)) \
	--robot-sn $(call pi_quote,$(ROBOT_SN)) --operator-name $(call pi_quote,$(OPERATOR_NAME)) \
	$(foreach port,$(PI_PORTS),--port $(call pi_quote,$(port)))

.PHONY: raspberry-pi-run
raspberry-pi-run:
	@test -n $(call pi_quote,$(and $(ROBOT_IP),$(ROBOT_SN),$(TEST))) || \
		(echo "Usage: make raspberry-pi-run ROBOT_IP=... ROBOT_SN=... TEST=z|ch8|ch96|gripper"; exit 1)
	$(PI_SSH) -t -- $(call pi_quote,$(PI_HOST)) $(call pi_quote,$(PI_RUN))

.PHONY: clean
clean:
	cd $(REPOSITORY_ROOT) && uv run --package productions-hardwares python -c "import pathlib, shutil; [shutil.rmtree(p, ignore_errors=True) for p in ['build', 'dist', '.pytest_cache']]; [p.unlink(missing_ok=True) for p in pathlib.Path('.').rglob('*.pyc')]; [shutil.rmtree(p, ignore_errors=True) for p in pathlib.Path('.').rglob('__pycache__')]"

.PHONY: help
help:
	@echo "make run                  Start interactive hardware app"
	@echo "make leveling             Start leveling CLI"
	@echo "make simulate             Run all leveling tests in simulation mode"
	@echo "make build                Build current-platform executable"
	@echo "make update-compensation  Update leveling_config.json"
	@echo "make test                 Run hardware tests"
	@echo "make raspberry-pi-test    Test the Raspberry Pi controller locally"
	@echo "make raspberry-pi-build   Package Raspberry Pi drivers and tests"
	@echo "make raspberry-pi-upload  Upload, create/update, and start the systemd service"
	@echo "make raspberry-pi-init    Deploy a cloned Pi, replace its key and register it (explicit PI_HOST required)"
	@echo "make raspberry-pi-code    Register the controller code on the platform"
	@echo "make raspberry-pi-status  Show the Raspberry Pi service status"
	@echo "make raspberry-pi-fixtures Check USB fixtures on Raspberry Pi"
	@echo "make raspberry-pi-run     Run parallelism tests on Raspberry Pi"
	@echo "make clean                Remove build artifacts"
	@echo "example:                  make raspberry-pi-init PI_HOST=opentrons@192.168.6.40"
