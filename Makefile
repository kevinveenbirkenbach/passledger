.PHONY: test test-quality

# Run the unit tests.
test:
	PYTHONPATH="$(CURDIR)/src" python3 -m unittest discover -s tests -t . -v

# Run the infinito-nexus/quality checks over the whole tree.
test-quality:
	quality check --all
