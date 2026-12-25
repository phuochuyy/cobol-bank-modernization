# Build the COBOL programs: those of project 1 into legacy/bin/, those of this project into bin/
COBC      ?= cobc
COBCFLAGS ?= -x -Wall -debug -I legacy/copybooks
BIN       := $(patsubst cobol/%.cbl,bin/%,$(wildcard cobol/*.cbl))

.PHONY: all legacy clean
all: legacy $(BIN)

legacy:
	$(MAKE) -C legacy

bin/%: cobol/%.cbl $(wildcard legacy/copybooks/*.cpy) | bin
	$(COBC) $(COBCFLAGS) -o $@ $<

bin:
	mkdir -p $@

clean:
	rm -rf bin
