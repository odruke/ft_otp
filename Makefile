NAME     := ft_otp
VENV     := .venv
PYTHON   := $(VENV)/bin/python
REQS     := requirements.txt
# Marker file: rebuilt (pip install re-run) whenever requirements.txt changes.
STAMP    := $(VENV)/.installed
# Desktop entry (opt-in, `make desktop`): GNOME on Wayland takes the dock icon
# from the desktop file named after the app_id (gui.APP_ID). Outside the repo.
DESKTOP  := $(HOME)/.local/share/applications/$(NAME).desktop
ICON     := $(CURDIR)/src/ft_otp/assets/$(NAME).svg
KEY_HEX  := key3.hex

all: $(STAMP)
	@chmod +x $(NAME)
	@echo "Virtual environment ready. Activate it with: source $(VENV)/bin/activate (or run: make shell)"

# make cannot activate the venv in the calling terminal (each recipe runs in a
# child shell), so open a new shell with the venv active. Leave it with `exit`.
shell: all
	@echo "Entering $(VENV) shell. Type 'exit' to leave."
	@VIRTUAL_ENV="$(abspath $(VENV))" PATH="$(abspath $(VENV))/bin:$$PATH" exec $${SHELL:-/bin/bash}

# Create the virtual environment only if it does not exist yet.
$(PYTHON):
	python3 -m venv $(VENV)

# `| $(PYTHON)`: order-only, so an existing venv is never recreated.
$(STAMP): $(REQS) | $(PYTHON)
	$(PYTHON) -m pip install -r $(REQS)
	@touch $@

test: all
	$(PYTHON) -m pytest

# Exec uses the venv's Python: a desktop launch does not activate the venv.
# Paths are quoted in Exec (the project path may contain spaces); Icon takes
# the raw path. Remove the entry with `make undesktop`.
desktop: all
	@mkdir -p "$(dir $(DESKTOP))"
	@printf '%s\n' \
		'[Desktop Entry]' \
		'Type=Application' \
		'Name=$(NAME)' \
		'Comment=TOTP generator' \
		'Exec="$(abspath $(PYTHON))" "$(CURDIR)/$(NAME)" -i' \
		'Icon=$(ICON)' \
		'Terminal=false' \
		'StartupWMClass=$(NAME)' \
		'Categories=Utility;' > "$(DESKTOP)"
	@if command -v desktop-file-validate >/dev/null; then desktop-file-validate "$(DESKTOP)"; fi
	@if command -v update-desktop-database >/dev/null; then update-desktop-database "$(dir $(DESKTOP))"; fi
	@echo "Installed $(DESKTOP)"

undesktop:
	rm -f "$(DESKTOP)"

hexkey:
	openssl rand -hex 32 | tr -d '\n' > $(KEY_HEX)

clean:
	find . -path ./$(VENV) -prune -o -name __pycache__ -type d -exec rm -rf {} +
	rm -rf .pytest_cache

fclean: clean
	rm -rf $(VENV)

# Separate make call: this one would still believe the deleted venv exists.
re: fclean
	$(MAKE) all

.PHONY: all shell test desktop undesktop clean fclean re
