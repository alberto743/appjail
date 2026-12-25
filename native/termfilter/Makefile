# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

# The C++ prototype of the terminal filter. Built in a test guest only (g++ and make are in tests/vm/packages.txt);
# never shipped, never built on the host.

CXX ?= g++
CXXFLAGS ?= -O2 -g -std=c++20 -Wall -Wextra -Werror -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fPIE
LDFLAGS ?= -pie -Wl,-z,relro,-z,now
OUT ?= termfilter

# A fixed target, and OUT quoted in the recipes: a path with a space stays one path (make would split a target).
build: termfilter.cpp
	$(CXX) $(CXXFLAGS) -o "$(OUT)" termfilter.cpp $(LDFLAGS)

clean:
	rm -f "$(OUT)"

.PHONY: build clean
