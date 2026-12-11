.PHONY: all catalog data report agent test
all: catalog data report agent test
catalog:
	python -m copilot.catalog
data:
	python -m copilot.generate
report:
	python -m copilot.report
agent:
	python -m agent.proposer
	python -m agent.approve list
test:
	python -m pytest -q
