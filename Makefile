.PHONY: check backend-check web-check rules-check contract-check

check:
	$(MAKE) backend-check
	$(MAKE) web-check
	$(MAKE) rules-check
	$(MAKE) contract-check

backend-check:
	@echo skip

web-check:
	@echo skip

rules-check:
	@echo skip

contract-check:
	@echo skip

