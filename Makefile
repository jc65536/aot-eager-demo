PYTHON ?= python3

.PHONY: check doctor
check:
	$(PYTHON) check.py

doctor:
	$(PYTHON) check.py --doctor
